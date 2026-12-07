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
import shutil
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


def _sanitize_filename(raw_name: str, fallback_prefix: str = "upload") -> str:
    """Strip directory traversal segments and unsafe characters from any user-provided filename."""
    cleaned = str(raw_name or "").replace("\x00", "").strip()
    leaf = Path(cleaned).name
    safe = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", leaf).lstrip(".")
    if not safe or safe in (".", ".."):
        return f"{fallback_prefix}_{int(time.time())}"
    return safe[:180]


def _is_allowed_media_origin(origin: str | None) -> bool:
    """Allow local MCP App iframes (Origin: null / localhost / webview schemes) while blocking arbitrary websites."""
    if not origin:
        return False
    raw = origin.strip()
    if raw == "null":
        return True
    parsed = urlparse(raw)
    if parsed.scheme in _ALLOWED_ORIGIN_SCHEMES:
        return True
    if parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost", "::1"):
        return True
    return False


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

    def _save(self, items: list[dict[str, Any]]) -> None:
        atomic_write_json(self.index_path, items)

    def add_item(
        self,
        *,
        source_path: Path,
        name: str,
        asset_type: str = "image",
        tags: list[str] | None = None,
        asset_id: str | None = None,
    ) -> dict[str, Any]:
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"IP asset file not found: {src}")
        item_id = f"ip_{secrets.token_hex(6)}"
        safe_ext = re.sub(r"[^a-zA-Z0-9.]", "", src.suffix.lower()) or ".bin"
        dest = self.root / f"{item_id}{safe_ext}"
        atomic_copy_file(src, dest)
        sha256 = compute_file_sha256(dest)
        item = {
            "id": item_id,
            "name": name or src.name,
            "asset_type": asset_type,
            "tags": list(tags or []),
            "local_path": str(dest.resolve()),
            "sha256": sha256,
            "asset_id": asset_id,
            "created_at": time.time(),
        }
        with self._lock:
            items = self.list_items()
            items.insert(0, item)
            self._save(items)
        return item

    def delete_item(self, item_id: str) -> bool:
        with self._lock:
            items = self.list_items()
            kept = []
            removed = None
            for it in items:
                if it.get("id") == item_id:
                    removed = it
                else:
                    kept.append(it)
            if removed is None:
                return False
            self._save(kept)
            try:
                removed_path = Path(removed["local_path"]).resolve()
                if removed_path.is_relative_to(self.root.resolve()):
                    removed_path.unlink(missing_ok=True)
            except OSError:
                pass
            return True


def _parse_multipart_form(content_type: str, body: bytes) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Parse multipart/form-data cleanly using stdlib email.parser (Python 3.12+ safe, no cgi module)."""
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = email.message_from_bytes(header_bytes + body)
    fields: dict[str, str] = {}
    files: list[dict[str, Any]] = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disp = part.get("Content-Disposition") or ""
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if filename:
                files.append(
                    {
                        "field": name or "file",
                        "filename": _sanitize_filename(filename),
                        "content_type": part.get_content_type(),
                        "data": payload,
                    }
                )
            elif name:
                fields[name] = payload.decode("utf-8", errors="replace")
            elif "form-data" in disp:
                continue
    return fields, files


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
        """Allowlist a single exact file without widening access to its parent directory."""
        resolved = Path(file_path).resolve()
        with self._lock:
            self._allowed_files.add(resolved)
            self._allowed_file_strs.add(str(resolved))

    def _fast_realpath(self, raw_path: str) -> str:
        # Short-TTL realpath cache (0.5s) preserves live symlink checks while eliminating burst syscall storms
        now = time.monotonic()
        hit = self._realpath_cache.get(raw_path)
        if hit is not None and (now - hit[1]) < 0.5:
            return hit[0]
        res = os.path.realpath(raw_path)
        if len(self._realpath_cache) > 2048:
            self._realpath_cache.clear()
        self._realpath_cache[raw_path] = (res, now)
        return res

    def _is_path_allowed(self, target: Path, *, raw_input: str = "") -> bool:
        if raw_input:
            if "\x00" in raw_input:
                return False
            if ".." in raw_input and ".." in Path(raw_input).parts:
                return False
        try:
            res_str = self._fast_realpath(os.fspath(target))
        except OSError:
            return False
        if res_str in self._allowed_file_strs:
            return True
        for root_str, root_pref in self._root_prefixes:
            if res_str == root_str or res_str.startswith(root_pref):
                return True
        return False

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
        if res_str not in self._allowed_file_strs and not any(
            res_str == r or res_str.startswith(rp) for r, rp in self._root_prefixes
        ):
            p = Path(res_str)
            with self._lock:
                self._allowed_files.add(p)
                self._allowed_file_strs.add(res_str)
        return f"{self.base_url}/media?path={quote(res_str)}"

    def start(self) -> str:
        if self._server is not None:
            return self.base_url

        daemon = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                logger.debug("MediaDaemon: " + format, *args)

            def _cors_and_security_headers(self) -> None:
                origin = self.headers.get("Origin")
                if _is_allowed_media_origin(origin):
                    self.send_header("Access-Control-Allow-Origin", origin.strip())
                    self.send_header("Vary", "Origin")
                    self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, DELETE, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
                    self.send_header("Access-Control-Expose-Headers", "Content-Range, Accept-Ranges, Content-Length")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "cross-origin")

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._cors_and_security_headers()
                self.send_header("Content-Security-Policy", "default-src 'none'")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _check_token(self) -> tuple[str, dict[str, list[str]]] | None:
                parsed = urlparse(self.path)
                parts = parsed.path.split("/", 3)
                # Expected: /s/<session_token>/<sub...>
                if len(parts) < 3 or parts[1] != "s" or not hmac.compare_digest(parts[2], daemon.session_token):
                    self._send_json(403, {"ok": False, "error": "invalid_session_token"})
                    return None
                sub = "/" + (parts[3] if len(parts) > 3 else "")
                return sub, parse_qs(parsed.query)

            def do_OPTIONS(self) -> None:  # noqa: N802
                origin = self.headers.get("Origin")
                if origin and not _is_allowed_media_origin(origin):
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(204)
                self._cors_and_security_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _serve_media(self, qs: dict[str, list[str]], head_only: bool = False) -> None:
                raw_path = (qs.get("path") or [""])[0]
                if not raw_path:
                    self._send_json(400, {"ok": False, "error": "missing_path"})
                    return
                decoded = unquote(raw_path)
                target = Path(decoded)
                if not daemon._is_path_allowed(target, raw_input=decoded):
                    self._send_json(403, {"ok": False, "error": "path_not_allowed"})
                    return
                resolved = target.resolve()
                if not resolved.exists() or not resolved.is_file():
                    self._send_json(404, {"ok": False, "error": "file_not_found"})
                    return

                file_size = resolved.stat().st_size
                ctype = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
                range_header = self.headers.get("Range")

                start = 0
                end = file_size - 1
                status_code = 200

                if range_header:
                    m = _RANGE_RE.match(range_header.strip())
                    if not m:
                        self.send_response(416)
                        self._cors_and_security_headers()
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    s_str, e_str = m.groups()
                    if s_str and e_str:
                        start, end = int(s_str), int(e_str)
                    elif s_str:
                        start = int(s_str)
                        end = file_size - 1
                    elif e_str:
                        suffix_len = int(e_str)
                        start = max(0, file_size - suffix_len)
                        end = file_size - 1
                    if start >= file_size or start > end:
                        self.send_response(416)
                        self._cors_and_security_headers()
                        self.send_header("Content-Range", f"bytes */{file_size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    end = min(end, file_size - 1)
                    status_code = 206

                content_len = (end - start + 1) if file_size > 0 else 0
                self.send_response(status_code)
                self._cors_and_security_headers()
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
                    remaining = content_len
                    while remaining > 0:
                        chunk = f.read(min(262144, remaining))
                        if not chunk:
                            break
                        try:
                            self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        remaining -= len(chunk)

            def do_HEAD(self) -> None:  # noqa: N802
                checked = self._check_token()
                if checked is None:
                    return
                sub, qs = checked
                if sub == "/media":
                    self._serve_media(qs, head_only=True)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                checked = self._check_token()
                if checked is None:
                    return
                sub, qs = checked
                if sub == "/health":
                    self._send_json(200, {"ok": True, "origin": daemon.origin})
                    return
                if sub == "/media":
                    self._serve_media(qs, head_only=False)
                    return
                if sub == "/ip-library":
                    items = []
                    for it in daemon.ip_library.list_items():
                        enriched = dict(it)
                        enriched["media_url"] = daemon.media_url_for(it["local_path"])
                        items.append(enriched)
                    self._send_json(200, {"ok": True, "items": items})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_DELETE(self) -> None:  # noqa: N802
                checked = self._check_token()
                if checked is None:
                    return
                sub, _ = checked
                if sub.startswith("/ip-library/"):
                    item_id = sub[len("/ip-library/") :]
                    deleted = daemon.ip_library.delete_item(item_id)
                    self._send_json(200 if deleted else 404, {"ok": deleted, "id": item_id})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                checked = self._check_token()
                if checked is None:
                    return
                sub, _ = checked
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                    return
                if length < 0:
                    self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                    return
                if length > 250 * 1024 * 1024:
                    self._send_json(413, {"ok": False, "error": "payload_too_large"})
                    return
                raw_body = self.rfile.read(length)
                ctype = self.headers.get("Content-Type") or ""

                if sub == "/upload":
                    fields, files = _parse_multipart_form(ctype, raw_body)
                    if not files:
                        self._send_json(400, {"ok": False, "error": "no_file_uploaded"})
                        return
                    up = files[0]
                    target_mode = fields.get("target", "project")
                    project_dir_str = fields.get("project_dir", "").strip()
                    if target_mode == "ip_library" or not project_dir_str:
                        dest_dir = daemon.data_dir / "uploads"
                    else:
                        pdir_raw = Path(project_dir_str)
                        # SECURITY: Never register arbitrary user-supplied directories into _allowed_roots!
                        if not daemon._is_path_allowed(pdir_raw, raw_input=project_dir_str):
                            self._send_json(403, {"ok": False, "error": "project_dir_not_allowed"})
                            return
                        dest_dir = pdir_raw.resolve() / "assets"
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    safe_name = _sanitize_filename(up["filename"])
                    dest_path = (dest_dir / safe_name).resolve()
                    if dest_path.parent != dest_dir.resolve():
                        self._send_json(403, {"ok": False, "error": "invalid_upload_filename"})
                        return
                    tmp_path = dest_dir / f".{safe_name}.{secrets.token_hex(4)}.tmp"
                    try:
                        tmp_path.write_bytes(up["data"])
                        os.replace(tmp_path, dest_path)
                    except BaseException:
                        tmp_path.unlink(missing_ok=True)
                        raise
                    sha256 = hashlib.sha256(up["data"]).hexdigest()

                    width = height = None
                    if (up["content_type"] or "").startswith("image/"):
                        try:
                            with Image.open(dest_path) as im:
                                width, height = im.size
                        except Exception:
                            pass

                    asset_type = "audio" if (up["content_type"] or "").startswith("audio/") else (
                        "video" if (up["content_type"] or "").startswith("video/") else "image"
                    )
                    ip_entry = None
                    if target_mode == "ip_library":
                        ip_entry = daemon.ip_library.add_item(
                            source_path=dest_path,
                            name=fields.get("name") or safe_name,
                            asset_type=asset_type,
                            tags=[t.strip() for t in fields.get("tags", "").split(",") if t.strip()],
                        )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "filename": safe_name,
                            "local_path": str(dest_path),
                            "sha256": sha256,
                            "size_bytes": len(up["data"]),
                            "asset_type": asset_type,
                            "width": width,
                            "height": height,
                            "media_url": daemon.media_url_for(dest_path),
                            "ip_item": ip_entry,
                        },
                    )
                    return

                try:
                    data = json.loads(raw_body.decode("utf-8") or "{}")
                except Exception:
                    self._send_json(400, {"ok": False, "error": "invalid_json"})
                    return

                if sub == "/crop-preview":
                    src_str = str(data.get("local_path") or "")
                    target_ratio = str(data.get("aspect_ratio") or "16:9")
                    mode = str(data.get("mode") or "crop")
                    src = Path(src_str)
                    if not daemon._is_path_allowed(src, raw_input=src_str) or not src.resolve().exists():
                        self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                        return
                    out = crop_image_for_aspect(src.resolve(), target_ratio, mode=mode)
                    with Image.open(out) as im:
                        w, h = im.size
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "local_path": str(out.resolve()),
                            "width": w,
                            "height": h,
                            "media_url": daemon.media_url_for(out),
                        },
                    )
                    return

                if sub == "/crop-compare":
                    src_str = str(data.get("local_path") or "")
                    target_ratio = str(data.get("aspect_ratio") or "16:9")
                    src = Path(src_str)
                    if not daemon._is_path_allowed(src, raw_input=src_str) or not src.resolve().exists():
                        self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                        return
                    crop_out = crop_image_for_aspect(src.resolve(), target_ratio, mode="crop")
                    pad_out = crop_image_for_aspect(src.resolve(), target_ratio, mode="blur_pad")
                    with Image.open(crop_out) as im1:
                        cw, ch = im1.size
                    with Image.open(pad_out) as im2:
                        pw, ph = im2.size
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "aspect_ratio": target_ratio,
                            "crop": {
                                "local_path": str(crop_out.resolve()),
                                "width": cw,
                                "height": ch,
                                "media_url": daemon.media_url_for(crop_out),
                            },
                            "blur_pad": {
                                "local_path": str(pad_out.resolve()),
                                "width": pw,
                                "height": ph,
                                "media_url": daemon.media_url_for(pad_out),
                            },
                        },
                    )
                    return

                if sub == "/reveal":
                    raw_p = str(data.get("path") or "")
                    target = Path(raw_p)
                    if not daemon._is_path_allowed(target, raw_input=raw_p) or not target.resolve().exists():
                        self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                        return
                    resolved = target.resolve()
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", "-R", str(resolved)])
                    elif sys.platform.startswith("linux"):
                        subprocess.Popen(["xdg-open", str(resolved.parent)])
                    elif sys.platform == "win32":
                        subprocess.Popen(["explorer", f"/select,{resolved}"])
                    self._send_json(200, {"ok": True, "revealed": str(resolved)})
                    return

                if sub == "/save-copy":
                    raw_p = str(data.get("path") or "")
                    src = Path(raw_p)
                    if not daemon._is_path_allowed(src, raw_input=raw_p) or not src.resolve().exists():
                        self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                        return
                    resolved_src = src.resolve()
                    dest_kind = str(data.get("destination") or "downloads").lower()
                    dest_root = (Path.home() / ("Desktop" if dest_kind == "desktop" else "Downloads")).resolve()
                    dest_root.mkdir(parents=True, exist_ok=True)
                    safe_out = _sanitize_filename(str(data.get("filename") or resolved_src.name), fallback_prefix="avt_export")
                    dest_file = (dest_root / safe_out).resolve()
                    if dest_file.parent != dest_root:
                        self._send_json(403, {"ok": False, "error": "invalid_destination_filename"})
                        return
                    atomic_copy_file(resolved_src, dest_file)
                    self._send_json(200, {"ok": True, "saved_to": str(dest_file)})
                    return

                if sub == "/ip-library":
                    raw_p = str(data.get("local_path") or "")
                    src = Path(raw_p)
                    if not daemon._is_path_allowed(src, raw_input=raw_p) or not src.resolve().exists():
                        self._send_json(403, {"ok": False, "error": "path_not_allowed_or_missing"})
                        return
                    item = daemon.ip_library.add_item(
                        source_path=src.resolve(),
                        name=str(data.get("name") or src.name),
                        asset_type=str(data.get("asset_type") or "image"),
                        tags=list(data.get("tags") or []),
                        asset_id=data.get("asset_id"),
                    )
                    item["media_url"] = daemon.media_url_for(item["local_path"])
                    self._send_json(200, {"ok": True, "item": item})
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = httpd.server_address[1]
        self._server = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, name="avt-media-daemon", daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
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
