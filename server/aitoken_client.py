"""Async client for aitoken.tools / cn.aitoken.tools multimodal video & image gateway."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from PIL import Image, ImageFilter, ImageOps

from auth_store import AuthStore
from errors import atomic_write_json, make_sibling_tmp_path
from redaction import redact_obj, redact_text

logger = logging.getLogger("avt.client")

ASPECT_RATIO_MAP: dict[str, tuple[int, int]] = {
    "16:9": (16, 9), "9:16": (9, 16), "21:9": (21, 9), "4:3": (4, 3), "3:4": (3, 4), "1:1": (1, 1),
}
SEEDANCE_MIN_SIDE = 300
SEEDANCE_MAX_SIDE = 6000


class AiTokenError(RuntimeError):
    """Structured error returned by aitoken.tools / cn.aitoken.tools API (always redacted)."""

    def __init__(self, message: str, *, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(redact_text(message))
        self.status_code = status_code
        self.payload = redact_obj(payload) if payload is not None else None


def _parse_retry_after(header_value: str | None, fallback: float) -> float:
    try:
        return max(0.01, min(float(header_value.strip()), 30.0)) if header_value else fallback
    except ValueError:
        return fallback


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_idempotency_key(project_id: str, shot_id: str, attempt: int = 1, suffix: str = "") -> str:
    raw = f"avt:{project_id}:{shot_id}:attempt-{attempt}:{suffix}"
    return f"avt-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:28]}"


def parse_aspect_ratio(ratio: str) -> tuple[int, int]:
    cleaned = (ratio or "16:9").strip()
    if cleaned in ASPECT_RATIO_MAP:
        return ASPECT_RATIO_MAP[cleaned]
    if ":" in cleaned:
        try:
            w, h = (int(x) for x in cleaned.split(":", 1))
            if w > 0 and h > 0:
                return (w, h)
        except ValueError:
            pass
    return (16, 9)


def _atomic_save(dest: Path, writer: Callable[[Path], None], *, suffix: str | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = make_sibling_tmp_path(dest, suffix=suffix)
    try:
        writer(tmp_p)
        os.replace(tmp_p, dest)
        return dest
    except BaseException:
        tmp_p.unlink(missing_ok=True)
        raise


def crop_image_for_aspect(
    image_path: Path, target_ratio: str = "16:9", *, mode: str = "crop",
    output_path: Path | None = None, min_side: int = SEEDANCE_MIN_SIDE, max_side: int = SEEDANCE_MAX_SIDE,
) -> Path:
    """Adapt any input image to target aspect ratio & Seedance 300..6000px even-dimension bounds."""
    src = Path(image_path)
    if not src.exists():
        raise FileNotFoundError(f"Source image not found: {src}")
    rw, rh = parse_aspect_ratio(target_ratio)
    target_ar = rw / rh

    with Image.open(src) as img_raw:
        img = ImageOps.exif_transpose(img_raw).convert("RGB")
        w, h = img.size
        src_ar = w / h
        if mode == "blur_pad":
            cw, ch = (w, int(round(w / target_ar))) if src_ar > target_ar else (int(round(h * target_ar)), h)
            bg = ImageOps.fit(img, (cw, ch), method=Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=max(12, min(cw, ch) // 25)))
            bg.paste(img, ((cw - w) // 2, (ch - h) // 2))
            result = bg
        elif abs(src_ar - target_ar) < 0.005:
            result = img.copy()
        elif src_ar > target_ar:
            nw = int(round(h * target_ar))
            left = max(0, (w - nw) // 2)
            result = img.crop((left, 0, left + nw, h))
        else:
            nh = int(round(w / target_ar))
            top = max(0, (h - nh) // 2)
            result = img.crop((0, top, w, top + nh))

        cw, ch = result.size
        scale = max(1.0, min_side / min(cw, ch)) if min(cw, ch) < min_side else 1.0
        if max(cw, ch) * scale > max_side:
            scale = max_side / max(cw, ch)
        fw, fh = max(min_side, int(round(cw * scale))), max(min_side, int(round(ch * scale)))
        fw, fh = fw + (fw % 2), fh + (fh % 2)
        if (fw, fh) != (cw, ch):
            result = result.resize((fw, fh), Image.Resampling.LANCZOS)
        out = output_path or (src.parent / f"{src.stem}_{target_ratio.replace(':', 'x')}_{mode}.png")
        return _atomic_save(out, lambda p: result.save(p, format="PNG"), suffix=".png")


class AssetUploadCache:
    """Persistent atomic SHA256 -> asset_id cache to reuse uploaded anchors across shots & chapters."""

    def __init__(self, cache_path: Path) -> None:
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._entries: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.cache_path.exists():
            return {}
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def get(self, station: str, sha256: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._entries.get(f"{station}:{sha256}")
            return dict(entry) if entry else None

    def put(self, station: str, sha256: str, entry: dict[str, Any]) -> None:
        with self._lock:
            self._entries[f"{station}:{sha256}"] = dict(entry)
            atomic_write_json(self.cache_path, self._entries)


def prepare_video_request_payload(
    *, prompt: str, model: str = "seedance-2.5", mode: str = "text_to_video", aspect_ratio: str = "16:9",
    duration: int = 5, resolution: str = "720p", draft: bool = False, draft_task_id: str | None = None,
    first_frame_asset_id: str | None = None, last_frame_asset_id: str | None = None,
    reference_image_asset_ids: list[str] | None = None, reference_video_asset_ids: list[str] | None = None,
    reference_audio_asset_id: str | None = None, generate_audio: bool = True,
    max_budget: float | None = None, allow_fallback: bool = False, fallback_models: list[str] | None = None,
) -> dict[str, Any]:
    """Validate and construct /v1/videos/generations request payload with Seedance guardrails."""
    norm_mode = (mode or "text_to_video").strip().lower()
    ref_images = [x for x in (reference_image_asset_ids or []) if x]
    ref_videos = [x for x in (reference_video_asset_ids or []) if x]
    if reference_audio_asset_id and not (first_frame_asset_id or ref_images or ref_videos):
        raise ValueError("reference_audio requires at least one visual reference input (requires_visual_input). Please bind a character/product anchor image before passing reference_audio.")
    eff_ratio = "adaptive" if model.lower().startswith("seedance") and norm_mode in ("first_frame", "first_last_frame") and first_frame_asset_id else aspect_ratio
    if draft_task_id:
        eff_res, eff_draft = ("1080p" if resolution in ("480p", "", None) else resolution), False
    elif draft:
        eff_res, eff_draft = "480p", True
    else:
        eff_res, eff_draft = (resolution or "720p"), False

    payload: dict[str, Any] = {
        "model": model, "prompt": prompt, "mode": norm_mode, "ratio": eff_ratio,
        "duration": max(1, int(duration)), "resolution": eff_res, "generate_audio": bool(generate_audio),
    }
    optional = {
        "draft": True if eff_draft else None, "draft_task_id": draft_task_id,
        "first_frame_asset_id": first_frame_asset_id, "last_frame_asset_id": last_frame_asset_id,
        "reference_image_asset_ids": ref_images or None, "reference_video_asset_ids": ref_videos or None,
        "reference_audio_asset_id": reference_audio_asset_id,
        "max_budget": round(float(max_budget), 4) if (max_budget is not None and max_budget > 0) else None,
        "allow_fallback": True if allow_fallback else None,
        "fallback_models": list(fallback_models) if (allow_fallback and fallback_models) else None,
    }
    return {**payload, **{k: v for k, v in optional.items() if v is not None}}


class AiTokenClient:
    """Async client encapsulating aitoken.tools / cn.aitoken.tools open APIs."""

    def __init__(
        self, auth_store: AuthStore, *, cache_dir: Path | None = None,
        timeout: float = 60.0, transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.auth_store, self.timeout, self._transport = auth_store, timeout, transport
        self.asset_cache = AssetUploadCache((cache_dir or auth_store.data_dir) / "asset_cache.json")
        self._models_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._upload_locks: dict[str, asyncio.Lock] = {}

    def _get_station_and_headers(self, station: str | None = None) -> tuple[str, str, dict[str, str]]:
        sid = station or self.auth_store.get_active_station()
        spec, api_key = self.auth_store.get_station_spec(sid), self.auth_store.get_api_key(sid)
        if not api_key:
            raise AiTokenError(f"未配置 {spec.label} 的 API Key。请先在 Antigravity Video Studio 面板保存密钥或完成一键登录。", status_code=401)
        return sid, spec.api_base, {"Authorization": f"Bearer {api_key}", "User-Agent": "antigravity-video-studio/0.4.0"}

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout or self.timeout, transport=self._transport, follow_redirects=True)

    async def _request_json(
        self, method: str, path: str, *, station: str | None = None, json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None, absolute_root: bool = False, max_retries: int = 3,
    ) -> dict[str, Any]:
        _, api_base, headers = self._get_station_and_headers(station)
        if extra_headers:
            headers.update(extra_headers)
        root = (api_base[:-3] if api_base.endswith("/v1") else api_base) if absolute_root else api_base
        url, last_exc = f"{root}{path}", None
        async with self._client() as client:
            for attempt in range(max_retries):
                try:
                    resp = await client.request(method, url, headers=headers, json=json_body)
                    if resp.status_code == 429 and attempt < max_retries - 1:
                        await asyncio.sleep(_parse_retry_after(resp.headers.get("Retry-After"), 1.5 * (attempt + 1)))
                        continue
                    if resp.status_code >= 500 and attempt < max_retries - 1:
                        await asyncio.sleep(0.8 * (2**attempt))
                        continue
                    if resp.status_code >= 400:
                        try:
                            err_payload = resp.json()
                        except Exception:
                            err_payload = {"detail": redact_text(resp.text[:400])}
                        err_obj = err_payload.get("error")
                        msg = err_obj.get("message") if isinstance(err_obj, dict) else (err_payload.get("detail") or err_payload.get("message") or resp.text[:300])
                        raise AiTokenError(f"API 请求失败 ({resp.status_code}): {redact_text(str(msg))}", status_code=resp.status_code, payload=err_payload)
                    return resp.json()
                except AiTokenError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    if attempt < max_retries - 1:
                        await asyncio.sleep(0.6 * (2**attempt))
                        continue
                    raise AiTokenError(f"网络请求失败: {redact_text(str(exc))}") from exc
        raise AiTokenError(f"请求重试耗尽: {redact_text(str(last_exc))}")

    async def test_connectivity(self, station: str | None = None) -> dict[str, Any]:
        sid = station or self.auth_store.get_active_station()
        spec, t0 = self.auth_store.get_station_spec(sid), time.perf_counter()
        quota = await self.get_quota(station=sid)
        latency_ms, models_count = round((time.perf_counter() - t0) * 1000, 1), 0
        try:
            models_count = len(await self.list_models(station=sid, force_refresh=True))
        except Exception:
            pass
        return {
            "ok": True, "station": sid, "station_label": spec.label, "api_base": spec.api_base, "latency_ms": latency_ms,
            "currency": quota["currency"], "available_balance": quota["available_balance"],
            "frozen_amount": quota["frozen_amount"], "models_count": models_count,
        }

    async def get_quota(self, station: str | None = None) -> dict[str, Any]:
        sid = station or self.auth_store.get_active_station()
        spec, data = self.auth_store.get_station_spec(sid), await self._request_json("GET", "/account/quota", station=sid)
        avail = float(data["available_balance"] if data.get("available_balance") is not None else data.get("balance", 0.0))
        frozen = float(data.get("frozen_amount") or data.get("reserved_balance") or 0.0)
        key_limit = data.get("key_limit")
        return {
            "station": sid, "currency": data.get("currency") or spec.currency, "currency_symbol": spec.currency_symbol,
            "available_balance": round(avail, 4), "frozen_amount": round(frozen, 4),
            "key_limit": float(key_limit) if key_limit is not None else None,
        }

    async def list_models(self, station: str | None = None, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        sid = station or self.auth_store.get_active_station()
        if not force_refresh and (cached := self._models_cache.get(sid)) and (time.time() - cached[0]) < 300:
            return list(cached[1])
        data = await self._request_json("GET", "/models", station=sid)
        items = data.get("data") if isinstance(data, dict) else data
        models = items if isinstance(items, list) else []
        self._models_cache[sid] = (time.time(), models)
        return list(models)

    async def _poll_asset_ready(
        self, asset: dict[str, Any], *, sid: str, poll_interval: float, max_wait: float, backoff: float = 1.4,
    ) -> str:
        asset_id, deadline, cur, wait_s = asset["id"], time.time() + max_wait, asset, poll_interval
        while cur.get("status") != "available":
            if cur.get("status") in ("failed", "rejected", "deleted"):
                raise AiTokenError(f"素材 {asset_id} 审核/处理失败: {cur.get('error') or cur.get('status')}", payload=cur)
            if time.time() > deadline:
                raise AiTokenError(f"等待素材 {asset_id} 就绪超时 ({max_wait}s)")
            await asyncio.sleep(wait_s)
            wait_s = min(wait_s * backoff, 5.0)
            cur = await self._request_json("GET", f"/assets/{asset_id}", station=sid)
        return asset_id

    async def upload_and_register_asset(
        self, local_path: Path, *, asset_type: str = "image", station: str | None = None,
        force: bool = False, poll_interval: float = 0.5, max_wait: float = 120.0,
    ) -> dict[str, Any]:
        """Upload local file via /v1/uploads -> presigned PUT -> complete -> /v1/assets with SHA256 dedup & lock."""
        path = Path(local_path)
        if not path.exists():
            raise FileNotFoundError(f"Asset file not found: {path}")
        sid, sha256 = station or self.auth_store.get_active_station(), compute_file_sha256(path)
        async with self._upload_locks.setdefault(f"{sid}:{sha256}", asyncio.Lock()):
            if not force and (cached := self.asset_cache.get(sid, sha256)) and cached.get("asset_id"):
                return {**cached, "reused_from_cache": True}
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            up = await self._request_json("POST", "/uploads", station=sid, json_body={"filename": path.name, "content_type": ctype, "size_bytes": path.stat().st_size, "sha256": sha256})
            if up.get("deduplicated") and up.get("asset_id"):
                res = {"asset_id": str(up["asset_id"]), "sha256": sha256, "status": "available", "asset_type": asset_type, "filename": path.name, "station": sid, "reused_from_cache": True}
                self.asset_cache.put(sid, sha256, res)
                return res
            up_headers = {**dict(up.get("headers") or {})}
            up_headers.setdefault("Content-Type", ctype)
            async with self._client(timeout=max(self.timeout, 180.0)) as client:
                put_resp = await client.put(up["upload_url"], content=path.read_bytes(), headers=up_headers)
                if put_resp.status_code >= 400:
                    raise AiTokenError(f"预签名文件上传失败 ({put_resp.status_code})", status_code=put_resp.status_code)
            await self._request_json("POST", f"/uploads/{up['upload_id']}/complete", station=sid, json_body={"sha256": sha256})
            asset = await self._request_json("POST", "/assets", station=sid, json_body={"upload_id": up["upload_id"], "type": asset_type, "name": path.name})
            asset_id = await self._poll_asset_ready(asset, sid=sid, poll_interval=poll_interval, max_wait=max_wait)
            res = {"asset_id": asset_id, "sha256": sha256, "status": "available", "asset_type": asset_type, "filename": path.name, "station": sid, "reused_from_cache": False}
            self.asset_cache.put(sid, sha256, res)
            return res

    async def import_asset_from_url(
        self, source_url: str, *, asset_type: str = "image", name: str = "imported_asset",
        station: str | None = None, poll_interval: float = 0.5, max_wait: float = 120.0,
    ) -> dict[str, Any]:
        sid = station or self.auth_store.get_active_station()
        asset = await self._request_json("POST", "/assets", station=sid, json_body={"source_url": source_url, "type": asset_type, "name": name})
        asset_id = await self._poll_asset_ready(asset, sid=sid, poll_interval=poll_interval, max_wait=max_wait, backoff=1.0)
        return {"asset_id": asset_id, "status": "available", "asset_type": asset_type, "filename": name, "station": sid, "reused_from_cache": False}

    async def generate_image(
        self, *, prompt: str, output_path: Path, model: str = "seedream-5.5",
        size: str = "1920x1080", station: str | None = None,
    ) -> dict[str, Any]:
        sid = station or self.auth_store.get_active_station()
        resp = await self._request_json("POST", "/images/generations", station=sid, json_body={"model": model, "prompt": prompt, "size": size, "response_format": "b64_json"})
        if not (data_list := resp.get("data") or []):
            raise AiTokenError("图片生成接口未返回图像数据", payload=resp)
        first, dest = data_list[0], Path(output_path)
        if first.get("b64_json"):
            _atomic_save(dest, lambda p: p.write_bytes(base64.b64decode(first["b64_json"])))
        elif first.get("url"):
            await self.download_file(first["url"], dest)
        else:
            raise AiTokenError("图片生成返回缺少 b64_json 或 url", payload=resp)
        return {"local_path": str(dest), "sha256": compute_file_sha256(dest), "model": model, "size": size, "charged_amount": float(resp.get("charged_amount") or 0.0)}

    async def submit_video_generation(self, payload: dict[str, Any], *, idempotency_key: str, station: str | None = None) -> dict[str, Any]:
        return await self._request_json("POST", "/videos/generations", station=station, json_body=payload, extra_headers={"Idempotency-Key": idempotency_key})

    async def cancel_video_generation(self, task_id: str, *, station: str | None = None) -> dict[str, Any]:
        for path in (f"/videos/tasks/{task_id}/cancel", f"/videos/generations/{task_id}/cancel"):
            try:
                return {"ok": True, "task_id": task_id, "upstream": await self._request_json("POST", path, station=station, max_retries=1)}
            except AiTokenError as exc:
                if exc.status_code != 404:
                    return {"ok": False, "task_id": task_id, "error": str(exc)}
        return {"ok": False, "task_id": task_id, "error": "cancel_endpoint_not_supported"}

    async def poll_video_generation(
        self, task_id: str, *, station: str | None = None, poll_interval: float = 2.0,
        max_wait: float = 900.0, cancel_event: asyncio.Event | None = None,
        on_progress: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> dict[str, Any]:
        sid = station or self.auth_store.get_active_station()
        started_at, wait_s = time.time(), max(0.05, poll_interval)
        deadline = started_at + max_wait
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError(f"Task {task_id} cancelled by user")
            _, api_base, headers = self._get_station_and_headers(sid)
            async with self._client() as client:
                resp = await client.get(f"{api_base}/videos/generations/{task_id}", headers=headers)
            if resp.status_code == 429:
                await asyncio.sleep(_parse_retry_after(resp.headers.get("Retry-After"), wait_s))
                continue
            if resp.status_code >= 500:
                if time.time() > deadline:
                    raise AiTokenError(f"轮询视频任务 {task_id} 服务端错误 ({resp.status_code})", status_code=resp.status_code)
                await asyncio.sleep(min(wait_s, 10.0))
                wait_s = min(wait_s * 1.5, 10.0)
                continue
            if resp.status_code >= 400:
                raise AiTokenError(f"查询视频任务 {task_id} 失败 ({resp.status_code}): {redact_text(resp.text[:300])}", status_code=resp.status_code)

            data = resp.json()
            pct = data.get("progress_pct") if data.get("progress_pct") is not None else data.get("progress")
            if pct is not None:
                data["progress_pct"] = max(0, min(100, int(pct)))
            elapsed = max(0.1, time.time() - started_at)
            if data.get("eta_sec") is None and data.get("progress_pct") and 0 < data["progress_pct"] < 100:
                data["eta_sec"] = max(1, int(round(elapsed * (100 - data["progress_pct"]) / data["progress_pct"])))
            data.setdefault("poll_after_sec", round(wait_s, 2))
            if on_progress is not None:
                try:
                    on_progress(data)
                except Exception:
                    pass

            status, phase = str(data.get("status") or "").lower(), str(data.get("phase") or data.get("stage") or "").lower()
            if status == "succeeded":
                data["progress_pct"], data["eta_sec"] = 100, 0
                return data
            if status in ("failed", "cancelled", "canceled", "rejected"):
                raise AiTokenError(f"视频生成任务 {task_id} 失败: {data.get('error') or status}", payload=data)
            if time.time() > deadline:
                raise AiTokenError(f"视频生成任务 {task_id} 轮询超时 ({max_wait}s)")
            sleep_for = min(float(data["poll_after_sec"]), 10.0) if (data.get("poll_after_sec") and poll_interval >= 1.0) else (min(wait_s, 2.0) if phase == "submitting" else wait_s)
            await asyncio.sleep(sleep_for)
            wait_s = min(wait_s * 1.25, 8.0)

    async def download_file(self, url: str, dest_path: Path, *, max_bytes: int = 2 * 1024**3) -> Path:
        if not str(url or "").lower().startswith(("http://", "https://")):
            raise ValueError("download_file 仅支持 http:// 或 https:// URL。")
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_path, written = make_sibling_tmp_path(dest, suffix=".part.tmp"), 0
        try:
            async with self._client(timeout=max(self.timeout, 300.0)) as client:
                async with client.stream("GET", url) as resp:
                    if resp.status_code >= 400:
                        raise AiTokenError(f"下载素材失败 ({resp.status_code})", status_code=resp.status_code)
                    with open(tmp_path, "wb") as f:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                            written += len(chunk)
                            if written > max_bytes:
                                raise AiTokenError(f"下载素材体积超出安全上限 ({max_bytes} bytes)")
                            f.write(chunk)
                        f.flush()
                        os.fsync(f.fileno())
            if written == 0:
                raise AiTokenError("下载素材返回空文件 (0 bytes)")
            os.replace(tmp_path, dest)
            return dest
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    async def download_task_outputs(self, task_data: dict[str, Any], *, dest_dir: Path, stem: str) -> dict[str, str | None]:
        dest_dir.mkdir(parents=True, exist_ok=True)
        out_block, res = task_data.get("output") or {}, {"local_video_path": None, "local_last_frame_path": None}
        for key, out_key, fname in (("video_url", "local_video_path", f"{stem}.mp4"), ("last_frame_url", "local_last_frame_path", f"{stem}_last_frame.png")):
            if url := (task_data.get(key) or out_block.get(key)):
                p = dest_dir / fname
                await self.download_file(str(url), p)
                res[out_key] = str(p)
        return res

    async def erase_video_subtitle(
        self, *, video_url: str | None = None, asset_id: str | None = None, station: str | None = None,
    ) -> dict[str, Any]:
        if not video_url and not asset_id:
            raise ValueError("erase_video_subtitle requires either video_url or asset_id.")
        body = {k: v for k, v in (("video_url", video_url), ("asset_id", asset_id)) if v}
        return await self._request_json("POST", "/api/v1/tools/erase-video-subtitle", station=station, json_body=body, absolute_root=True)
