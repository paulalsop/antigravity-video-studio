"""Dual-station credential store (aitoken.tools / cn.aitoken.tools) and hardened loopback OAuth callback."""

from __future__ import annotations

import hmac
import html as html_lib
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from errors import atomic_write_json
from redaction import make_private, mask_api_key, redact_text

logger = logging.getLogger("avt.auth")

ALLOWED_CALLBACK_ORIGINS = frozenset({"https://aitoken.tools", "https://cn.aitoken.tools", "https://www.aitoken.tools"})
_BASE_SEC_HEADERS = (
    ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
)


def _is_allowed_callback_origin(origin: str | None) -> bool:
    if not origin:
        return False
    cleaned = origin.strip().rstrip("/")
    if cleaned in ALLOWED_CALLBACK_ORIGINS:
        return True
    parsed = urlparse(cleaned)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")


@dataclass(frozen=True)
class StationSpec:
    id: str
    label: str
    short_label: str
    web_base: str
    api_base: str
    currency: str
    currency_symbol: str


STATIONS: dict[str, StationSpec] = {
    "cn": StationSpec("cn", "国内站 cn.aitoken.tools", "CN · cn-api", "https://cn.aitoken.tools", "https://cn-api.aitoken.tools/v1", "CNY", "¥"),
    "global": StationSpec("global", "国际站 aitoken.tools", "Global · api", "https://aitoken.tools", "https://api.aitoken.tools/v1", "USD", "$"),
}


def detect_station_from_key(api_key: str) -> str:
    return "cn" if (api_key or "").strip().startswith("sk-cn-") else "global"


def resolve_station_spec(station: str, api_base_override: str | None = None) -> StationSpec:
    sid = "cn" if station == "cn" else "global"
    base_spec = STATIONS[sid]
    env_key = "AVT_CN_API_BASE" if sid == "cn" else "AVT_GLOBAL_API_BASE"
    return replace(base_spec, api_base=(api_base_override or os.environ.get(env_key) or base_spec.api_base).rstrip("/"))


class AuthStore:
    """Stores per-station API keys privately (0600, atomic os.replace) under ${PLUGIN_DATA}/credentials.json."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.credentials_path = self.data_dir / "credentials.json"
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load()
        if self.credentials_path.exists():
            make_private(self.credentials_path)

    def _load(self) -> dict[str, Any]:
        default_data: dict[str, Any] = {"active_station": "cn", "stations": {}}
        if not self.credentials_path.exists():
            return default_data
        try:
            raw = json.loads(self.credentials_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                default_data["active_station"] = raw.get("active_station") if raw.get("active_station") in STATIONS else "cn"
                if isinstance(raw.get("stations"), dict):
                    default_data["stations"] = raw["stations"]
        except Exception as exc:
            logger.warning("Failed to load credentials.json: %s", redact_text(str(exc)))
        return default_data

    def _save(self) -> None:
        atomic_write_json(self.credentials_path, self._data, private=True)

    def _resolve_sid(self, station: str | None) -> str:
        return station if station in STATIONS else self.get_active_station()

    def save_api_key(
        self, api_key: str, *, station: str | None = None, api_base_override: str | None = None, source: str = "manual",
    ) -> dict[str, Any]:
        cleaned = (api_key or "").strip()
        if not cleaned or len(cleaned) < 8 or any(c.isspace() for c in cleaned):
            raise ValueError("API Key 格式无效（长度过短或包含非法空白字符），请检查 sk-cn-... 或 sk-... 密钥。")
        target = station if station in STATIONS else detect_station_from_key(cleaned)
        with self._lock:
            entry: dict[str, Any] = {"api_key": cleaned, "saved_at": time.time(), "source": source}
            if api_base_override:
                entry["api_base_override"] = api_base_override.rstrip("/")
            self._data.setdefault("stations", {})[target] = entry
            self._data["active_station"] = target
            self._save()
        logger.info("Saved API key for station=%s (%s)", target, mask_api_key(cleaned))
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
                stations.pop(self._resolve_sid(station), None)
            self._save()
        return self.get_public_status()

    def get_active_station(self) -> str:
        with self._lock:
            sid = self._data.get("active_station", "cn")
            return sid if sid in STATIONS else "cn"

    def get_api_key(self, station: str | None = None) -> str | None:
        with self._lock:
            entry = self._data.get("stations", {}).get(self._resolve_sid(station))
            if isinstance(entry, dict) and entry.get("api_key"):
                return str(entry["api_key"])
        env_key = os.environ.get("AVT_API_KEY")
        return env_key.strip() if env_key and (station is None or station == detect_station_from_key(env_key)) else None

    def get_station_spec(self, station: str | None = None) -> StationSpec:
        with self._lock:
            sid = self._resolve_sid(station)
            entry = self._data.get("stations", {}).get(sid) or {}
            override = entry.get("api_base_override") if isinstance(entry, dict) else None
        return resolve_station_spec(sid, api_base_override=override)

    def get_public_status(self) -> dict[str, Any]:
        with self._lock:
            active_sid = self.get_active_station()
            spec, raw_key = self.get_station_spec(active_sid), self.get_api_key(active_sid)
            configured = {
                sid: {
                    "station": sid, "label": st.label, "short_label": st.short_label,
                    "authenticated": bool(k := self.get_api_key(sid)), "key_masked": mask_api_key(k) if k else "",
                    "currency": st.currency, "currency_symbol": st.currency_symbol,
                    "web_base": st.web_base, "api_base": self.get_station_spec(sid).api_base,
                }
                for sid, st in STATIONS.items()
            }
            return {
                "authenticated": bool(raw_key), "station": active_sid, "station_label": spec.label,
                "station_short": spec.short_label, "web_base": spec.web_base, "api_base": spec.api_base,
                "currency": spec.currency, "currency_symbol": spec.currency_symbol,
                "key_masked": mask_api_key(raw_key) if raw_key else "", "configured_stations": configured,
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
    status: str = "pending"
    consumed: bool = False
    error: str | None = None
    _server: HTTPServer | None = None
    _thread: threading.Thread | None = None
    _timer: threading.Timer | None = None

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        srv, self._server = self._server, None
        if srv is not None:
            for fn in (srv.shutdown, srv.server_close):
                try:
                    fn()
                except Exception:
                    pass

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id, "station": self.station, "port": self.port,
            "auth_url": self.auth_url, "callback_url": self.callback_url,
            "status": self.status, "error": self.error, "expires_in_seconds": max(0, int(self.expires_at - time.time())),
        }


class BrowserAuthManager:
    """Manages ephemeral 127.0.0.1 callback receivers for one-click /cli-auth web login with anti-replay & CSRF."""

    def __init__(self, auth_store: AuthStore, default_ttl_seconds: int = 600) -> None:
        self.auth_store = auth_store
        self.default_ttl_seconds = default_ttl_seconds
        self._lock = threading.RLock()
        self._sessions: dict[str, LoopbackAuthSession] = {}

    def start_session(self, station: str | None = None, *, ttl_seconds: int | None = None) -> dict[str, Any]:
        sid = station if station in STATIONS else self.auth_store.get_active_station()
        spec = self.auth_store.get_station_spec(sid)
        ttl = max(5, int(ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds))
        self.close_all()
        session_id, state_token, now = secrets.token_hex(8), secrets.token_urlsafe(24), time.time()
        holder: dict[str, LoopbackAuthSession] = {}
        auth_store, manager = self.auth_store, self

        class CallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("Loopback auth callback: %s", redact_text(fmt % args))

            def _sec_headers(self) -> None:
                if _is_allowed_callback_origin(origin := self.headers.get("Origin")):
                    for k, v in (
                        ("Access-Control-Allow-Origin", origin.strip()), ("Vary", "Origin"),
                        ("Access-Control-Allow-Methods", "POST, GET, OPTIONS"), ("Access-Control-Allow-Headers", "Content-Type, Accept"),
                    ):
                        self.send_header(k, v)
                for k, v in _BASE_SEC_HEADERS:
                    self.send_header(k, v)

            def _send(self, code: int, ctype: str, body: bytes, csp: str | None = None) -> None:
                self.send_response(code)
                self._sec_headers()
                if csp:
                    self.send_header("Content-Security-Policy", csp)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                self._send(code, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

            def _send_html(self, code: int, title: str, body: str) -> None:
                st, sb = html_lib.escape(title), html_lib.escape(body)
                doc = (
                    f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'/><title>{st}</title>"
                    "<style>body{font-family:-apple-system,sans-serif;background:#0b0d13;color:#f4f4f5;display:grid;place-items:center;height:100vh;margin:0}"
                    ".card{background:#141824;border:1px solid rgba(255,255,255,.12);border-radius:14px;padding:28px 34px;max-width:440px;text-align:center}"
                    "h2{margin:0 0 10px;font-size:18px}p{color:#a1a1aa;font-size:13.5px;line-height:1.6}</style>"
                    "<script>try{if(window.location.search){window.history.replaceState({},document.title,window.location.pathname);}}catch(e){}</script>"
                    f"</head><body><div class='card'><h2>{st}</h2><p>{sb}</p></div></body></html>"
                ).encode("utf-8")
                self._send(code, "text/html; charset=utf-8", doc, "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")

            def _reply(self, wants_json: bool, code: int, err: str, title: str, msg: str) -> None:
                self._send_json(code, {"ok": False, "error": err}) if wants_json else self._send_html(code, title, msg)

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self._sec_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _handle_callback(self, params: dict[str, str], wants_json: bool) -> None:
                with manager._lock:
                    sess = holder.get("session")
                    if sess is None:
                        return self._send_json(500, {"ok": False, "error": "session_unavailable"})
                    if sess.consumed or sess.status == "completed":
                        return self._reply(wants_json, 409, "session_already_consumed", "授权令牌已使用", "该一次性授权回调已被消费，请勿重复提交。")
                    if time.time() > sess.expires_at or sess.status == "expired":
                        sess.status = "expired"
                        return self._reply(wants_json, 410, "session_expired", "授权已超时", "本次授权链接已过期，请回到 Antigravity Video Studio 重新点击一键登录。")
                    got_state = params.get("state", "")
                    if not got_state or not hmac.compare_digest(got_state, sess.state):
                        sess.error = "invalid_state"
                        return self._reply(wants_json, 403, "invalid_state", "安全校验失败", "State 防伪令牌不匹配，已拒绝本次回调。")
                    api_key = (params.get("api_key") or params.get("secret") or "").strip()
                    if not api_key:
                        sess.status, sess.error = "error", "missing_api_key"
                        return self._reply(wants_json, 400, "missing_api_key", "缺少 API Key", "回调中未包含有效密钥，请重试。")
                    try:
                        cb_st = params.get("station")
                        eff_st = cb_st if cb_st in STATIONS else detect_station_from_key(api_key)
                        auth_store.save_api_key(api_key, station=eff_st, source="browser_callback")
                        sess.station, sess.status, sess.consumed, sess.error = eff_st, "completed", True, None
                    except Exception as exc:
                        sess.status, sess.error = "error", redact_text(str(exc))
                        return self._reply(wants_json, 400, sess.error, "凭证保存失败", sess.error)
                if wants_json:
                    self._send_json(200, {"ok": True, "station": sess.station})
                else:
                    self._send_html(200, "Antigravity Video Studio 授权成功", "您的专用 API Key 已以 0600 本地权限原子落盘，现在可以关闭此页面并返回 Antigravity 继续创作。")
                threading.Thread(target=manager._finalize_session, args=(sess.session_id,), daemon=True).start()

            def do_POST(self) -> None:  # noqa: N802
                if urlparse(self.path).path != "/callback":
                    return self._send_json(404, {"ok": False, "error": "not_found"})
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    return self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                if length < 0 or length > 65536:
                    return self._send_json(413, {"ok": False, "error": "payload_too_large"})
                raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
                ctype = (self.headers.get("Content-Type") or "").lower()
                wants_json = "application/json" in ctype or "application/json" in (self.headers.get("Accept") or "").lower()
                if "application/json" in ctype:
                    try:
                        parsed = json.loads(raw_body)
                        params = {str(k): str(v) for k, v in parsed.items() if v is not None} if isinstance(parsed, dict) else {}
                    except Exception:
                        return self._send_json(400, {"ok": False, "error": "invalid_json"})
                else:
                    params = {k: v[0] for k, v in parse_qs(raw_body, keep_blank_values=False).items() if v}
                self._handle_callback(params, wants_json=wants_json)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    return self._send_json(200, {"ok": True})
                if parsed.path != "/callback":
                    return self._send_json(404, {"ok": False, "error": "not_found"})
                self._handle_callback({k: v[0] for k, v in parse_qs(parsed.query, keep_blank_values=False).items() if v}, wants_json=False)

        httpd = HTTPServer(("127.0.0.1", 0), CallbackHandler)
        port = httpd.server_address[1]
        query = urlencode({"port": port, "state": state_token, "client": "avt"})
        session = LoopbackAuthSession(
            session_id=session_id, station=sid, state=state_token, port=port,
            auth_url=f"{spec.web_base}/cli-auth?{query}", callback_url=f"http://127.0.0.1:{port}/callback",
            created_at=now, expires_at=now + ttl, _server=httpd,
        )
        holder["session"] = session
        session._thread = threading.Thread(target=httpd.serve_forever, name=f"avt-auth-{session_id}", daemon=True)
        session._thread.start()

        def _expire() -> None:
            with self._lock:
                if session.status == "pending":
                    session.status = "expired"
                session.close()

        session._timer = threading.Timer(float(ttl), _expire)
        session._timer.daemon = True
        session._timer.start()
        with self._lock:
            self._sessions[session_id] = session
        return session.to_public_dict()

    def _finalize_session(self, session_id: str) -> None:
        time.sleep(0.15)
        with self._lock:
            if (sess := self._sessions.get(session_id)) is not None:
                sess.close()

    def poll_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                return {"session_id": session_id, "status": "not_found", "auth": self.auth_store.get_public_status()}
            if sess.status == "pending" and time.time() > sess.expires_at:
                sess.status = "expired"
                sess.close()
            return {**sess.to_public_dict(), "auth": self.auth_store.get_public_status()}

    def close_all(self) -> None:
        with self._lock:
            for sess in list(self._sessions.values()):
                if sess.status == "pending":
                    sess.status = "expired"
                sess.close()
