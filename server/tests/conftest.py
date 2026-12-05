"""Shared mock aitoken.tools HTTP transport and real minimal MP4 fixtures (zero real API spend)."""

from __future__ import annotations

import base64
import io
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from auth_store import AuthStore
from aitoken_client import AiTokenClient
from motion_renderer import resolve_ffmpeg_bin


def make_test_png_bytes(width: int = 640, height: int = 480, color: tuple[int, int, int] = (249, 115, 22)) -> bytes:
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_real_mp4(dest: Path, *, width: int = 1280, height: int = 720, fps: int = 24, duration: float = 1.2, freq: int = 440) -> Path:
    """Synthesize a real valid H.264/AAC MP4 locally via FFmpeg for authentic integration tests."""
    ffmpeg = resolve_ffmpeg_bin("ffmpeg")
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={width}x{height}:rate={fps}:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:sample_rate=44100:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(dest),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dest


def make_real_wav(dest: Path, *, duration: float = 1.5, freq: int = 520) -> Path:
    ffmpeg = resolve_ffmpeg_bin("ffmpeg")
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:sample_rate=48000:duration={duration}",
            "-ac",
            "2",
            str(dest),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dest


class MockAiTokenGateway:
    """In-memory mock of aitoken.tools & cn.aitoken.tools endpoints with full call recording."""

    def __init__(self, sample_mp4_bytes: bytes, sample_png_bytes: bytes) -> None:
        self.sample_mp4_bytes = sample_mp4_bytes
        self.sample_png_bytes = sample_png_bytes
        self.requests: list[dict[str, Any]] = []
        self.upload_calls = 0
        self.asset_polls: dict[str, int] = {}
        self.video_polls: dict[str, int] = {}
        self.video_tasks: dict[str, dict[str, Any]] = {}
        self.balance_cny = 186.40
        self.balance_usd = 42.50
        self.inject_429_once = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        path = request.url.path
        body_json = None
        if request.content and "application/json" in (request.headers.get("content-type") or ""):
            try:
                body_json = json.loads(request.content.decode("utf-8"))
            except Exception:
                body_json = None

        self.requests.append(
            {
                "method": request.method,
                "url": url,
                "path": path,
                "headers": dict(request.headers),
                "json": body_json,
            }
        )

        # Presigned PUT storage mock
        if request.method == "PUT" and "mock-storage.local" in url:
            return httpx.Response(200, json={"ok": True})

        # CDN media download mock
        if request.method == "GET" and "mock-cdn.local" in url:
            if url.endswith(".mp4"):
                return httpx.Response(200, content=self.sample_mp4_bytes, headers={"Content-Type": "video/mp4"})
            return httpx.Response(200, content=self.sample_png_bytes, headers={"Content-Type": "image/png"})

        is_cn = "cn-api.aitoken.tools" in url

        if request.method == "GET" and path.endswith("/account/quota"):
            return httpx.Response(
                200,
                json={
                    "available_balance": self.balance_cny if is_cn else self.balance_usd,
                    "frozen_amount": 1.25 if is_cn else 0.2,
                    "key_limit": 500.0 if is_cn else 100.0,
                    "currency": "CNY" if is_cn else "USD",
                },
            )

        if request.method == "GET" and path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "seedance-2.5",
                            "type": "video",
                            "supports_draft": True,
                            "pricing": {
                                "480p_per_second": 0.025 if is_cn else 0.004,
                                "720p_per_second": 0.072 if is_cn else 0.011,
                                "1080p_per_second": 0.105 if is_cn else 0.016,
                            },
                        },
                        {
                            "id": "seedream-5.5",
                            "type": "image",
                            "pricing": {"per_image": 0.15 if is_cn else 0.02},
                        },
                    ]
                },
            )

        if request.method == "POST" and path.endswith("/uploads"):
            self.upload_calls += 1
            uid = f"up_{self.upload_calls:04d}"
            return httpx.Response(
                200,
                json={
                    "upload_id": uid,
                    "upload_url": f"https://mock-storage.local/upload/{uid}",
                    "headers": {"x-amz-acl": "private"},
                },
            )

        if request.method == "POST" and "/uploads/" in path and path.endswith("/complete"):
            return httpx.Response(200, json={"ok": True, "status": "completed"})

        if request.method == "POST" and path.endswith("/assets"):
            aid = f"asset_{len(self.asset_polls) + 1:04d}"
            self.asset_polls[aid] = 0
            return httpx.Response(200, json={"id": aid, "status": "processing"})

        if request.method == "GET" and "/assets/" in path:
            aid = path.rsplit("/", 1)[-1]
            self.asset_polls[aid] = self.asset_polls.get(aid, 0) + 1
            status = "available" if self.asset_polls[aid] >= 1 else "processing"
            return httpx.Response(200, json={"id": aid, "status": status})

        if request.method == "POST" and path.endswith("/images/generations"):
            b64 = base64.b64encode(self.sample_png_bytes).decode("ascii")
            return httpx.Response(
                200,
                json={
                    "data": [{"b64_json": b64}],
                    "charged_amount": 0.15 if is_cn else 0.02,
                },
            )

        if request.method == "POST" and path.endswith("/videos/generations"):
            tid = f"vid_{len(self.video_tasks) + 1:04d}"
            payload = body_json or {}
            self.video_tasks[tid] = {
                "id": tid,
                "payload": payload,
                "idempotency_key": request.headers.get("idempotency-key"),
            }
            self.video_polls[tid] = 0
            return httpx.Response(200, json={"id": tid, "status": "queued", "phase": "submitting"})

        if request.method == "GET" and "/videos/generations/" in path:
            tid = path.rsplit("/", 1)[-1]
            count = self.video_polls.get(tid, 0) + 1
            self.video_polls[tid] = count
            task_info = self.video_tasks.get(tid, {})
            payload = task_info.get("payload") or {}
            if count == 1:
                return httpx.Response(200, json={"id": tid, "status": "processing", "phase": "submitting", "progress": 15})
            if count == 2 and self.inject_429_once:
                self.inject_429_once = False
                return httpx.Response(429, headers={"Retry-After": "0.02"}, json={"error": {"message": "rate_limited"}})
            if count == 2:
                return httpx.Response(200, json={"id": tid, "status": "processing", "phase": "rendering", "progress": 65})
            is_draft = bool(payload.get("draft"))
            res = "480p" if is_draft else (payload.get("resolution") or "1080p")
            charged = 0.38 if is_draft else 1.45
            return httpx.Response(
                200,
                json={
                    "id": tid,
                    "status": "succeeded",
                    "phase": "completed",
                    "progress": 100,
                    "resolution": res,
                    "duration": payload.get("duration", 5),
                    "charged_amount": charged,
                    "video_url": f"https://mock-cdn.local/videos/{tid}.mp4",
                    "last_frame_url": f"https://mock-cdn.local/frames/{tid}_last.png",
                },
            )

        if request.method == "POST" and path.endswith("/tools/erase-video-subtitle"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "output_video_url": "https://mock-cdn.local/videos/erased.mp4",
                },
            )

        return httpx.Response(404, json={"error": {"message": f"Unhandled mock path: {path}"}})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture(scope="session")
def sample_mp4_bytes(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    d = tmp_path_factory.mktemp("sample_media")
    mp4 = make_real_mp4(d / "sample_ai.mp4", width=1280, height=720, fps=24, duration=1.0)
    return mp4.read_bytes()


@pytest.fixture
def mock_gateway(sample_mp4_bytes: bytes) -> MockAiTokenGateway:
    return MockAiTokenGateway(sample_mp4_bytes, make_test_png_bytes(800, 600))


@pytest.fixture
def auth_store(tmp_path: Path) -> AuthStore:
    return AuthStore(tmp_path / "plugin_data")


@pytest.fixture
def mock_client(auth_store: AuthStore, mock_gateway: MockAiTokenGateway, tmp_path: Path) -> AiTokenClient:
    auth_store.save_api_key("sk-cn-testsecret1234567890")
    return AiTokenClient(
        auth_store,
        cache_dir=tmp_path / "plugin_data",
        transport=mock_gateway.transport(),
    )
