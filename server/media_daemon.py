"""Local 127.0.0.1 token-gated media streaming (HTTP 206 Range), direct upload, Finder reveal & IP library daemon."""

from __future__ import annotations

import email
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from PIL import Image

from aitoken_client import compute_file_sha256, crop_image_for_aspect
from errors import atomic_copy_file, atomic_write_json

logger = logging.getLogger("avt.media_daemon")

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
_ALLOWED_ORIGIN_SCHEMES = frozenset({"vscode-webview", "antigravity", "tauri", "app", "chrome-extension"})
_MEDIA_SEC_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "cross-origin"),
)


def _sanitize_filename(raw_name: str, fallback_prefix: str = "upload") -> str:
    """Strip directory traversal segments and unsafe characters from any user-provided filename."""
    leaf = Path(str(raw_name or "").replace("\x00", "").strip()).name
    safe = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", leaf).lstrip(".")
    return safe[:180] if safe and safe not in (".", "..") else f"{fallback_prefix}_{int(time.time())}"


def _is_allowed_media_origin(origin: str | None) -> bool:
    """Allow local MCP App iframes (Origin: null / localhost / webview schemes) while blocking arbitrary websites."""
    if not origin:
        return False
    raw = origin.strip()
    if raw == "null":
        return True
    parsed = urlparse(raw)
    return parsed.scheme in _ALLOWED_ORIGIN_SCHEMES or (
        parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost", "::1")
    )


class IPLibraryStore:
    """Global persistent IP asset library (${PLUGIN_DATA}/ip_library/) shared across all projects."""

    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir) / "ip_library"
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "index.json"
        self._lock = threading.RLock()

    def list_items(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.index_path.exists():
                return []
            try:
                data = json.loads(self.index_path.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def add_item(
        self, *, source_path: Path, name: str, asset_type: str = "image",
        tags: list[str] | None = None, asset_id: str | None = None,
    ) -> dict[str, Any]:
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"IP asset file not found: {src}")
        item_id = f"ip_{secrets.token_hex(6)}"
        dest = self.root / f"{item_id}{re.sub(r'[^a-zA-Z0-9.]', '', src.suffix.lower()) or '.bin'}"
        atomic_copy_file(src, dest)
        item = {
            "id": item_id, "name": name or src.name, "asset_type": asset_type, "tags": list(tags or []),
            "local_path": str(dest.resolve()), "sha256": compute_file_sha256(dest),
            "asset_id": asset_id, "created_at": time.time(),
        }
        with self._lock:
            atomic_write_json(self.index_path, [item, *self.list_items()])
        return item

    def delete_item(self, item_id: str) -> bool:
        with self._lock:
            items = self.list_items()
            removed = next((it for it in items if it.get("id") == item_id), None)
            if removed is None:
                return False
            atomic_write_json(self.index_path, [it for it in items if it.get("id") != item_id])
            try:
                rp = Path(removed["local_path"]).resolve()
                if rp.is_relative_to(self.root.resolve()):
                    rp.unlink(missing_ok=True)
            except OSError:
                pass
            return True


def _parse_multipart_form(content_type: str, body: bytes) -> tuple[dict[str, str], list[dict[str, Any]]]:
    msg = email.message_from_bytes(f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body)
    fields: dict[str, str] = {}
    files: list[dict[str, Any]] = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            name, filename, payload = part.get_param("name", header="content-disposition"), part.get_filename(), part.get_payload(decode=True) or b""
            if filename:
                files.append({"field": name or "file", "filename": _sanitize_filename(filename), "content_type": part.get_content_type(), "data": payload})
            elif name:
                fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


def _image_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


class MediaDaemon:
    """Strictly 127.0.0.1-bound local media server with constant-time session token, strict roots & HTTP 206 Range."""

    def __init__(self, data_dir: Path, allowed_roots: list[Path] | None = None) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.ip_library = IPLibraryStore(self.data_dir)
        self.session_token = secrets.token_urlsafe(24)
        self._lock = threading.RLock()
        self._allowed_roots: list[Path] = [self.data_dir]
        self._root_prefixes: list[tuple[str, str]] = [(str(self.data_dir), str(self.data_dir) + os.sep)]
        self._allowed_files: set[Path] = set()
        self._allowed_file_strs: set[str] = set()
        self._realpath_cache: dict[str, tuple[str, float]] = {}
        for r in allowed_roots or []:
            self.register_root(r)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def register_root(self, root: Path) -> None:
        resolved = Path(root).resolve()
        rstr = str(resolved)
        with self._lock:
            if resolved not in self._allowed_roots:
                self._allowed_roots.append(resolved)
                self._root_prefixes.append((rstr, rstr if rstr.endswith(os.sep) else rstr + os.sep))

    def register_file(self, file_path: Path) -> None:
        resolved = Path(file_path).resolve()
        with self._lock:
            self._allowed_files.add(resolved)
            self._allowed_file_strs.add(str(resolved))

    def _fast_realpath(self, raw_path: str) -> str:
        now = time.monotonic()
        if (hit := self._realpath_cache.get(raw_path)) is not None and (now - hit[1]) < 0.5:
            return hit[0]
        res = os.path.realpath(raw_path)
        if len(self._realpath_cache) > 2048:
            self._realpath_cache.clear()
        self._realpath_cache[raw_path] = (res, now)
        return res

    def _is_resolved_allowed(self, res_str: str) -> bool:
        return res_str in self._allowed_file_strs or any(res_str == r or res_str.startswith(rp) for r, rp in self._root_prefixes)

    def _is_path_allowed(self, target: Path, *, raw_input: str = "") -> bool:
        if raw_input and ("\x00" in raw_input or (".." in raw_input and ".." in Path(raw_input).parts)):
            return False
        try:
            res_str = self._fast_realpath(os.fspath(target))
        except OSError:
            return False
        return self._is_resolved_allowed(res_str)

    def _resolve_allowed_live(self, raw_input: str) -> Path | None:
        if not raw_input or "\x00" in raw_input or (".." in raw_input and ".." in Path(raw_input).parts):
            return None
        try:
            res_str = os.path.realpath(raw_input)
        except OSError:
            return None
        return Path(res_str) if self._is_resolved_allowed(res_str) else None

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def base_url(self) -> str:
        return f"{self.origin}/s/{self.session_token}"

    def media_url_for(self, local_path: str | Path | None) -> str | None:
        if not local_path:
            return None
        res_str = self._fast_realpath(os.fspath(local_path))
        if res_str not in self._allowed_file_strs and not any(res_str == r or res_str.startswith(rp) for r, rp in self._root_prefixes):
            with self._lock:
                self._allowed_files.add(Path(res_str))
                self._allowed_file_strs.add(res_str)
        return f"{self.base_url}/media?path={quote(res_str)}"

    def start(self) -> str:
        if self._server is not None:
            return self.base_url
        daemon = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("MediaDaemon: " + fmt, *args)

            def _sec_headers(self) -> None:
                if _is_allowed_media_origin(origin := self.headers.get("Origin")):
                    for k, v in (
                        ("Access-Control-Allow-Origin", origin.strip()), ("Vary", "Origin"),
                        ("Access-Control-Allow-Methods", "GET, HEAD, POST, DELETE, OPTIONS"),
                        ("Access-Control-Allow-Headers", "Content-Type, Range"),
                        ("Access-Control-Expose-Headers", "Content-Range, Accept-Ranges, Content-Length"),
                    ):
                        self.send_header(k, v)
                for k, v in _MEDIA_SEC_HEADERS:
                    self.send_header(k, v)

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._sec_headers()
                for k, v in (
                    ("Content-Security-Policy", "default-src 'none'"), ("Content-Type", "application/json; charset=utf-8"),
                    ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                ):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _check_token(self) -> tuple[str, dict[str, list[str]]] | None:
                parsed = urlparse(self.path)
                parts = parsed.path.split("/", 3)
                if len(parts) < 3 or parts[1] != "s" or not hmac.compare_digest(parts[2], daemon.session_token):
                    self._send_json(403, {"ok": False, "error": "invalid_session_token"})
                    return None
                return "/" + (parts[3] if len(parts) > 3 else ""), parse_qs(parsed.query)

            def _require_allowed(self, raw_p: str) -> Path | None:
                resolved = daemon._resolve_allowed_live(raw_p)
                if resolved is None or not resolved.exists():
                    self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                    return None
                return resolved

            def _send_empty(self, status: int, extra: tuple[tuple[str, str], ...] = (), *, sec: bool = True) -> None:
                self.send_response(status)
                if sec:
                    self._sec_headers()
                for k, v in extra:
                    self.send_header(k, v)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_OPTIONS(self) -> None:  # noqa: N802
                origin = self.headers.get("Origin")
                if origin and not _is_allowed_media_origin(origin):
                    return self._send_empty(403, sec=False)
                self._send_empty(204)

            def _serve_media(self, qs: dict[str, list[str]], head_only: bool = False) -> None:
                raw_path = (qs.get("path") or [""])[0]
                if not raw_path:
                    return self._send_json(400, {"ok": False, "error": "missing_path"})
                decoded = unquote(raw_path)
                resolved = daemon._resolve_allowed_live(decoded)
                if resolved is None:
                    return self._send_json(403, {"ok": False, "error": "path_not_allowed"})
                if not resolved.exists() or not resolved.is_file():
                    return self._send_json(404, {"ok": False, "error": "file_not_found"})

                file_size = resolved.stat().st_size
                ctype = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
                start, end, status_code = 0, file_size - 1, 200
                if range_header := self.headers.get("Range"):
                    m = _RANGE_RE.match(range_header.strip())
                    if not m:
                        return self._send_empty(416, (("Content-Range", f"bytes */{file_size}"),))
                    s_str, e_str = m.groups()
                    start = int(s_str) if s_str else (max(0, file_size - int(e_str)) if e_str else 0)
                    end = int(e_str) if (s_str and e_str) else file_size - 1
                    if start >= file_size or start > end:
                        return self._send_empty(416, (("Content-Range", f"bytes */{file_size}"),))
                    end, status_code = min(end, file_size - 1), 206

                content_len = (end - start + 1) if file_size > 0 else 0
                self.send_response(status_code)
                self._sec_headers()
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(content_len))
                if status_code == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.end_headers()
                if head_only or content_len == 0:
                    return
                with open(resolved, "rb") as f:
                    f.seek(start)
                    rem = content_len
                    while rem > 0 and (chunk := f.read(min(262144, rem))):
                        try:
                            self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        rem -= len(chunk)

            def do_HEAD(self) -> None:  # noqa: N802
                if (checked := self._check_token()) is None:
                    return
                sub, qs = checked
                self._serve_media(qs, head_only=True) if sub == "/media" else self._send_empty(404, sec=False)

            def do_GET(self) -> None:  # noqa: N802
                if (checked := self._check_token()) is None:
                    return
                sub, qs = checked
                if sub == "/health":
                    return self._send_json(200, {"ok": True, "origin": daemon.origin})
                if sub == "/media":
                    return self._serve_media(qs, head_only=False)
                if sub == "/ip-library":
                    items = [{**it, "media_url": daemon.media_url_for(it["local_path"])} for it in daemon.ip_library.list_items()]
                    return self._send_json(200, {"ok": True, "items": items})
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_DELETE(self) -> None:  # noqa: N802
                if (checked := self._check_token()) is None:
                    return
                sub, _ = checked
                if sub.startswith("/ip-library/"):
                    item_id = sub[len("/ip-library/"):]
                    deleted = daemon.ip_library.delete_item(item_id)
                    return self._send_json(200 if deleted else 404, {"ok": deleted, "id": item_id})
                self._send_json(404, {"ok": False, "error": "not_found"})

            def _handle_upload(self, ctype: str, raw_body: bytes) -> None:
                fields, files = _parse_multipart_form(ctype, raw_body)
                if not files:
                    return self._send_json(400, {"ok": False, "error": "no_file_uploaded"})
                up, target_mode, pdir_str = files[0], fields.get("target", "project"), fields.get("project_dir", "").strip()
                if target_mode == "ip_library" or not pdir_str:
                    dest_dir = daemon.data_dir / "uploads"
                else:
                    if (pdir_live := daemon._resolve_allowed_live(pdir_str)) is None:
                        return self._send_json(403, {"ok": False, "error": "project_dir_not_allowed"})
                    dest_dir = pdir_live / "assets"
                dest_dir.mkdir(parents=True, exist_ok=True)
                safe_name = _sanitize_filename(up["filename"])
                dest_path = (dest_dir / safe_name).resolve()
                if dest_path.parent != dest_dir.resolve() or dest_path.is_symlink():
                    return self._send_json(403, {"ok": False, "error": "invalid_upload_filename"})
                tmp_path = dest_dir / f".{safe_name}.{secrets.token_hex(4)}.tmp"
                try:
                    tmp_path.write_bytes(up["data"])
                    os.replace(tmp_path, dest_path)
                except BaseException:
                    tmp_path.unlink(missing_ok=True)
                    raise
                up_ct, width, height = up["content_type"] or "", None, None
                if up_ct.startswith("image/"):
                    try:
                        width, height = _image_size(dest_path)
                    except Exception:
                        pass
                asset_type = "audio" if up_ct.startswith("audio/") else ("video" if up_ct.startswith("video/") else "image")
                ip_entry = (
                    daemon.ip_library.add_item(
                        source_path=dest_path, name=fields.get("name") or safe_name, asset_type=asset_type,
                        tags=[t.strip() for t in fields.get("tags", "").split(",") if t.strip()],
                    )
                    if target_mode == "ip_library" else None
                )
                self._send_json(200, {
                    "ok": True, "filename": safe_name, "local_path": str(dest_path),
                    "sha256": hashlib.sha256(up["data"]).hexdigest(), "size_bytes": len(up["data"]),
                    "asset_type": asset_type, "width": width, "height": height,
                    "media_url": daemon.media_url_for(dest_path), "ip_item": ip_entry,
                })

            def _crop_variant(self, src: Path, ratio: str, mode: str) -> dict[str, Any]:
                out = crop_image_for_aspect(src, ratio, mode=mode)
                w, h = _image_size(out)
                return {"local_path": str(out.resolve()), "width": w, "height": h, "media_url": daemon.media_url_for(out)}

            def do_POST(self) -> None:  # noqa: N802
                if (checked := self._check_token()) is None:
                    return
                sub, _ = checked
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    return self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                if length < 0:
                    return self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                if length > 250 * 1024 * 1024:
                    return self._send_json(413, {"ok": False, "error": "payload_too_large"})
                raw_body = self.rfile.read(length)
                if sub == "/upload":
                    return self._handle_upload(self.headers.get("Content-Type") or "", raw_body)
                try:
                    data = json.loads(raw_body.decode("utf-8") or "{}")
                except Exception:
                    return self._send_json(400, {"ok": False, "error": "invalid_json"})

                if sub in ("/crop-preview", "/crop-compare"):
                    if (src := self._require_allowed(str(data.get("local_path") or ""))) is None:
                        return
                    ratio = str(data.get("aspect_ratio") or "16:9")
                    if sub == "/crop-preview":
                        return self._send_json(200, {"ok": True, **self._crop_variant(src, ratio, str(data.get("mode") or "crop"))})
                    return self._send_json(200, {"ok": True, "aspect_ratio": ratio, **{m: self._crop_variant(src, ratio, m) for m in ("crop", "blur_pad")}})

                if sub == "/reveal":
                    if (resolved := self._require_allowed(str(data.get("path") or ""))) is None:
                        return
                    cmd = ["open", "-R", str(resolved)] if sys.platform == "darwin" else (["xdg-open", str(resolved.parent)] if sys.platform.startswith("linux") else ["explorer", f"/select,{resolved}"])
                    subprocess.Popen(cmd)
                    return self._send_json(200, {"ok": True, "revealed": str(resolved)})

                if sub == "/save-copy":
                    if (resolved_src := self._require_allowed(str(data.get("path") or ""))) is None:
                        return
                    dest_root = (Path.home() / ("Desktop" if str(data.get("destination") or "downloads").lower() == "desktop" else "Downloads")).resolve()
                    dest_root.mkdir(parents=True, exist_ok=True)
                    dest_file = (dest_root / _sanitize_filename(str(data.get("filename") or resolved_src.name), fallback_prefix="avt_export")).resolve()
                    if dest_file.parent != dest_root:
                        return self._send_json(403, {"ok": False, "error": "invalid_destination_filename"})
                    atomic_copy_file(resolved_src, dest_file)
                    return self._send_json(200, {"ok": True, "saved_to": str(dest_file)})

                if sub == "/ip-library":
                    if (src := self._require_allowed(str(data.get("local_path") or ""))) is None:
                        return
                    item = daemon.ip_library.add_item(
                        source_path=src, name=str(data.get("name") or src.name),
                        asset_type=str(data.get("asset_type") or "image"),
                        tags=list(data.get("tags") or []), asset_id=data.get("asset_id"),
                    )
                    item["media_url"] = daemon.media_url_for(item["local_path"])
                    return self._send_json(200, {"ok": True, "item": item})

                self._send_json(404, {"ok": False, "error": "not_found"})

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port, self._server = httpd.server_address[1], httpd
        self._thread = threading.Thread(target=httpd.serve_forever, name="avt-media-daemon", daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
        srv, self._server = self._server, None
        if srv is not None:
            for fn in (srv.shutdown, srv.server_close):
                try:
                    fn()
                except Exception:
                    pass
