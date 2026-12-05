"""Dual-station credential store (aitoken.tools / cn.aitoken.tools) and loopback OAuth callback."""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from redaction import make_private, mask_api_key, private_opener, redact_text

logger = logging.getLogger("avt.auth")


@dataclass(frozen=True)
class StationSpec:
    id: str
    label: str
    web_base: str
    api_base: str
    currency: str
    currency_symbol: str


STATIONS: dict[str, StationSpec] = {
    "cn": StationSpec(
        id="cn",
        label="国内站 cn.aitoken.tools",
        web_base="https://cn.aitoken.tools",
        api_base="https://cn-api.aitoken.tools/v1",
        currency="CNY",
        currency_symbol="¥",
    ),
    "global": StationSpec(
        id="global",
        label="国际站 aitoken.tools",
        web_base="https://aitoken.tools",
        api_base="https://api.aitoken.tools/v1",
        currency="USD",
        currency_symbol="$",
    ),
}


def detect_station_from_key(api_key: str) -> str:
    """Automatically route sk-cn-* keys to the CN station and other sk-* keys to Global."""
    raw = (api_key or "").strip()
    if raw.startswith("sk-cn-"):
        return "cn"
    return "global"


def resolve_station_spec(station: str, api_base_override: str | None = None) -> StationSpec:
    """Resolve station metadata with optional env/custom API base override."""
    sid = "cn" if station == "cn" else "global"
    base_spec = STATIONS[sid]
    env_key = "AVT_CN_API_BASE" if sid == "cn" else "AVT_GLOBAL_API_BASE"
    effective_api = (api_base_override or os.environ.get(env_key) or base_spec.api_base).rstrip("/")
    return StationSpec(
        id=base_spec.id,
        label=base_spec.label,
        web_base=base_spec.web_base,
        api_base=effective_api,
        currency=base_spec.currency,
        currency_symbol=base_spec.currency_symbol,
    )


class AuthStore:
    """Stores per-station API keys privately (0600) under ${PLUGIN_DATA}/credentials.json."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.credentials_path = self.data_dir / "credentials.json"
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        default_data: dict[str, Any] = {
            "active_station": "cn",
            "stations": {},
        }
        if not self.credentials_path.exists():
            return default_data
        try:
            raw = json.loads(self.credentials_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                default_data["active_station"] = (
                    raw.get("active_station") if raw.get("active_station") in STATIONS else "cn"
                )
                if isinstance(raw.get("stations"), dict):
                    default_data["stations"] = raw["stations"]
        except Exception as exc:
            logger.warning("Failed to load credentials.json: %s", redact_text(str(exc)))
        return default_data

    def _save(self) -> None:
        payload = json.dumps(self._data, indent=2, ensure_ascii=False)
        with open(self.credentials_path, "w", encoding="utf-8", opener=private_opener) as f:
            f.write(payload)
        make_private(self.credentials_path)

    def save_api_key(
        self,
        api_key: str,
        *,
        station: str | None = None,
        api_base_override: str | None = None,
        source: str = "manual",
    ) -> dict[str, Any]:
        cleaned = (api_key or "").strip()
        if not cleaned or len(cleaned) < 8:
            raise ValueError("API Key 格式无效，长度过短。")
        target_station = station if station in STATIONS else detect_station_from_key(cleaned)
        with self._lock:
            stations = self._data.setdefault("stations", {})
            entry: dict[str, Any] = {
                "api_key": cleaned,
                "saved_at": time.time(),
                "source": source,
            }
            if api_base_override:
                entry["api_base_override"] = api_base_override.rstrip("/")
            stations[target_station] = entry
            self._data["active_station"] = target_station
            self._save()
        logger.info("Saved API key for station=%s (%s)", target_station, mask_api_key(cleaned))
        return self.get_public_status()

    def switch_station(self, station: str) -> dict[str, Any]:
        if station not in STATIONS:
            raise ValueError(f"Unsupported station '{station}'. Expected 'cn' or 'global'.")
        with self._lock:
            self._data["active_station"] = station
            self._save()
        return self.get_public_status()

    def logout(self, station: str | None = None) -> dict[str, Any]:
        with self._lock:
            stations = self._data.setdefault("stations", {})
            if station == "all":
                stations.clear()
            else:
                target = station if station in STATIONS else self._data.get("active_station", "cn")
                stations.pop(target, None)
            self._save()
        return self.get_public_status()

    def get_active_station(self) -> str:
        with self._lock:
            sid = self._data.get("active_station", "cn")
            return sid if sid in STATIONS else "cn"

    def get_api_key(self, station: str | None = None) -> str | None:
        """Internal use only: retrieve raw API key for outbound HTTP auth headers."""
        with self._lock:
            sid = station if station in STATIONS else self.get_active_station()
            entry = self._data.get("stations", {}).get(sid)
            if isinstance(entry, dict) and entry.get("api_key"):
                return str(entry["api_key"])
        # Optional env fallback for headless CI/automation
        env_key = os.environ.get("AVT_API_KEY")
        if env_key:
            detected = detect_station_from_key(env_key)
            if station is None or station == detected:
                return env_key.strip()
        return None

    def get_station_spec(self, station: str | None = None) -> StationSpec:
        with self._lock:
            sid = station if station in STATIONS else self.get_active_station()
            entry = self._data.get("stations", {}).get(sid) or {}
            override = entry.get("api_base_override") if isinstance(entry, dict) else None
        return resolve_station_spec(sid, api_base_override=override)

    def get_public_status(self) -> dict[str, Any]:
        """Return redacted authentication status safe for LLM and UI consumption."""
        with self._lock:
            active_sid = self.get_active_station()
            spec = self.get_station_spec(active_sid)
            raw_key = self.get_api_key(active_sid)
            configured: dict[str, dict[str, Any]] = {}
            for sid, st in STATIONS.items():
                k = self.get_api_key(sid)
                configured[sid] = {
                    "station": sid,
                    "label": st.label,
                    "authenticated": bool(k),
                    "key_masked": mask_api_key(k) if k else "",
                    "currency": st.currency,
                    "currency_symbol": st.currency_symbol,
                    "web_base": st.web_base,
                    "api_base": self.get_station_spec(sid).api_base,
                }
            return {
                "authenticated": bool(raw_key),
                "station": active_sid,
                "station_label": spec.label,
                "web_base": spec.web_base,
                "api_base": spec.api_base,
                "currency": spec.currency,
                "currency_symbol": spec.currency_symbol,
                "key_masked": mask_api_key(raw_key) if raw_key else "",
                "configured_stations": configured,
            }


@dataclass
class LoopbackAuthSession:
    session_id: str
    station: str
    state: str
    port: int
    auth_url: str
    callback_url: str
    created_at: float
    expires_at: float
    status: str = "pending"  # pending | completed | expired | error
    error: str | None = None
    _server: HTTPServer | None = None
    _thread: threading.Thread | None = None
    _timer: threading.Timer | None = None

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "station": self.station,
            "port": self.port,
            "auth_url": self.auth_url,
            "callback_url": self.callback_url,
            "status": self.status,
            "error": self.error,
            "expires_in_seconds": max(0, int(self.expires_at - time.time())),
        }


class BrowserAuthManager:
    """Manages ephemeral 127.0.0.1 callback receivers for one-click /cli-auth web login."""

    def __init__(self, auth_store: AuthStore, default_ttl_seconds: int = 600) -> None:
        self.auth_store = auth_store
        self.default_ttl_seconds = default_ttl_seconds
        self._lock = threading.RLock()
        self._sessions: dict[str, LoopbackAuthSession] = {}

    def start_session(
        self,
        station: str | None = None,
        *,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        sid = station if station in STATIONS else self.auth_store.get_active_station()
        spec = self.auth_store.get_station_spec(sid)
        ttl = max(5, int(ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds))

        # Close any previous pending sessions to avoid lingering sockets.
        self.close_all()

        session_id = secrets.token_hex(8)
        state_token = secrets.token_urlsafe(24)
        now = time.time()

        session_holder: dict[str, LoopbackAuthSession] = {}
        auth_store = self.auth_store
        manager = self

        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                logger.debug("Loopback auth callback: %s", redact_text(format % args))

            def _send_html(self, status_code: int, title: str, body: str) -> None:
                html = (
                    "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/>"
                    f"<title>{title}</title>"
                    "<style>body{font-family:-apple-system,sans-serif;background:#0b0d13;color:#f4f4f5;"
                    "display:grid;place-items:center;height:100vh;margin:0}.card{background:#141824;"
                    "border:1px solid rgba(255,255,255,.12);border-radius:14px;padding:28px 34px;max-width:440px;"
                    "text-align:center}h2{margin:0 0 10px;font-size:18px}p{color:#a1a1aa;font-size:13.5px;line-height:1.6}</style>"
                    f"</head><body><div class='card'><h2>{title}</h2><p>{body}</p></div></body></html>"
                ).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)

            def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def _handle_callback(self, params: dict[str, str], wants_json: bool) -> None:
                sess = session_holder.get("session")
                if sess is None:
                    self._send_json(500, {"ok": False, "error": "session_unavailable"})
                    return
                if time.time() > sess.expires_at or sess.status == "expired":
                    sess.status = "expired"
                    if wants_json:
                        self._send_json(410, {"ok": False, "error": "session_expired"})
                    else:
                        self._send_html(410, "授权已超时", "本次授权链接已过期，请回到 Antigravity Video Studio 重新点击一键登录。")
                    return

                got_state = params.get("state", "")
                if not got_state or not hmac.compare_digest(got_state, sess.state):
                    sess.error = "invalid_state"
                    if wants_json:
                        self._send_json(403, {"ok": False, "error": "invalid_state"})
                    else:
                        self._send_html(403, "安全校验失败", "State 防伪令牌不匹配，已拒绝本次回调。")
                    return

                api_key = (params.get("api_key") or params.get("secret") or "").strip()
                cb_station = params.get("station")
                if not api_key:
                    sess.status = "error"
                    sess.error = "missing_api_key"
                    if wants_json:
                        self._send_json(400, {"ok": False, "error": "missing_api_key"})
                    else:
                        self._send_html(400, "缺少 API Key", "回调中未包含有效密钥，请重试。")
                    return

                try:
                    eff_station = cb_station if cb_station in STATIONS else detect_station_from_key(api_key)
                    auth_store.save_api_key(api_key, station=eff_station, source="browser_callback")
                    sess.station = eff_station
                    sess.status = "completed"
                    sess.error = None
                except Exception as exc:
                    sess.status = "error"
                    sess.error = redact_text(str(exc))
                    if wants_json:
                        self._send_json(400, {"ok": False, "error": sess.error})
                    else:
                        self._send_html(400, "凭证保存失败", sess.error)
                    return

                if wants_json:
                    self._send_json(200, {"ok": True, "station": sess.station})
                else:
                    self._send_html(
                        200,
                        "Antigravity Video Studio 授权成功",
                        "您的专用 API Key 已以 0600 本地加密权限保存，现在可以关闭此页面并返回 Antigravity 继续创作。",
                    )
                # Shut down temporary server cleanly on a background thread.
                threading.Thread(target=manager._finalize_session, args=(sess.session_id,), daemon=True).start()

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                length = int(self.headers.get("Content-Length") or "0")
                raw_body = self.rfile.read(min(length, 65536)).decode("utf-8", errors="replace")
                content_type = (self.headers.get("Content-Type") or "").lower()
                params: dict[str, str] = {}
                wants_json = "application/json" in content_type or "application/json" in (
                    self.headers.get("Accept") or ""
                ).lower()
                if "application/json" in content_type:
                    try:
                        parsed_json = json.loads(raw_body)
                        if isinstance(parsed_json, dict):
                            params = {str(k): str(v) for k, v in parsed_json.items() if v is not None}
                    except Exception:
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                else:
                    qs = parse_qs(raw_body, keep_blank_values=False)
                    params = {k: v[0] for k, v in qs.items() if v}
                self._handle_callback(params, wants_json=wants_json)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._send_json(200, {"ok": True})
                    return
                if parsed.path != "/callback":
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                qs = parse_qs(parsed.query, keep_blank_values=False)
                params = {k: v[0] for k, v in qs.items() if v}
                self._handle_callback(params, wants_json=False)

        httpd = HTTPServer(("127.0.0.1", 0), CallbackHandler)
        port = httpd.server_address[1]
        query = urlencode({"port": port, "state": state_token, "client": "avt"})
        auth_url = f"{spec.web_base}/cli-auth?{query}"
        callback_url = f"http://127.0.0.1:{port}/callback"

        session = LoopbackAuthSession(
            session_id=session_id,
            station=sid,
            state=state_token,
            port=port,
            auth_url=auth_url,
            callback_url=callback_url,
            created_at=now,
            expires_at=now + ttl,
            _server=httpd,
        )
        session_holder["session"] = session

        thread = threading.Thread(target=httpd.serve_forever, name=f"avt-auth-{session_id}", daemon=True)
        thread.start()
        session._thread = thread

        def _expire() -> None:
            with self._lock:
                if session.status == "pending":
                    session.status = "expired"
                session.close()

        timer = threading.Timer(float(ttl), _expire)
        timer.daemon = True
        timer.start()
        session._timer = timer

        with self._lock:
            self._sessions[session_id] = session

        return session.to_public_dict()

    def _finalize_session(self, session_id: str) -> None:
        time.sleep(0.15)
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is not None:
                sess.close()

    def poll_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                return {
                    "session_id": session_id,
                    "status": "not_found",
                    "auth": self.auth_store.get_public_status(),
                }
            if sess.status == "pending" and time.time() > sess.expires_at:
                sess.status = "expired"
                sess.close()
            result = sess.to_public_dict()
            result["auth"] = self.auth_store.get_public_status()
            return result

    def close_all(self) -> None:
        with self._lock:
            for sess in list(self._sessions.values()):
                if sess.status == "pending":
                    sess.status = "expired"
                sess.close()
