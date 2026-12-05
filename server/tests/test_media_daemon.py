"""Tests for MediaDaemon: token isolation, HTTP 206 Range streaming, Multipart upload, crop preview & IP library."""

from __future__ import annotations

from pathlib import Path

import httpx

from media_daemon import MediaDaemon
from tests.conftest import make_test_png_bytes


def test_media_daemon_range_206_upload_crop_and_ip_library(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "projects" / "demo"
    (proj_dir / "assets").mkdir(parents=True, exist_ok=True)

    daemon = MediaDaemon(data_dir, allowed_roots=[proj_dir])
    base_url = daemon.start()
    try:
        # 1. Invalid session token MUST be rejected with 403
        bad = httpx.get(f"{daemon.origin}/s/wrong_token/health", timeout=5.0)
        assert bad.status_code == 403

        # 2. Valid health check
        ok = httpx.get(f"{base_url}/health", timeout=5.0)
        assert ok.status_code == 200 and ok.json()["ok"] is True

        # 3. Path traversal / unauthorized root MUST be rejected with 403
        secret_file = tmp_path / "outside.bin"
        secret_file.write_bytes(b"TOP_SECRET")
        trav = httpx.get(f"{base_url}/media", params={"path": str(secret_file)}, timeout=5.0)
        assert trav.status_code == 403

        # 4. HTTP 206 Partial Content Range streaming
        video_blob = bytes(range(256)) * 64  # 16,384 bytes
        media_file = proj_dir / "assets" / "clip.mp4"
        media_file.write_bytes(video_blob)
        media_url = daemon.media_url_for(media_file)
        assert media_url

        r_part = httpx.get(media_url, headers={"Range": "bytes=100-1099"}, timeout=5.0)
        assert r_part.status_code == 206
        assert r_part.headers["accept-ranges"] == "bytes"
        assert r_part.headers["content-range"] == f"bytes 100-1099/{len(video_blob)}"
        assert r_part.content == video_blob[100:1100]

        r_invalid = httpx.get(media_url, headers={"Range": "bytes=999999-1000000"}, timeout=5.0)
        assert r_invalid.status_code == 416

        # 5. Multipart direct upload -> writes file, computes sha256, returns dimensions
        png_bytes = make_test_png_bytes(800, 1200)
        up = httpx.post(
            f"{base_url}/upload",
            data={"project_dir": str(proj_dir), "target": "project"},
            files={"file": ("product_shot.png", png_bytes, "image/png")},
            timeout=5.0,
        )
        assert up.status_code == 200
        up_json = up.json()
        assert up_json["ok"] is True
        assert up_json["width"] == 800 and up_json["height"] == 1200
        assert Path(up_json["local_path"]).exists()

        # 6. Interactive smart crop preview (blur_pad to 16:9)
        crop = httpx.post(
            f"{base_url}/crop-preview",
            json={"local_path": up_json["local_path"], "aspect_ratio": "16:9", "mode": "blur_pad"},
            timeout=5.0,
        )
        assert crop.status_code == 200
        cj = crop.json()
        assert cj["ok"] is True
        assert abs((cj["width"] / cj["height"]) - (16 / 9)) < 0.02

        # 7. Global IP library CRUD
        add_ip = httpx.post(
            f"{base_url}/ip-library",
            json={"local_path": up_json["local_path"], "name": "招牌纯钛杯", "asset_type": "image", "tags": ["ecommerce"]},
            timeout=5.0,
        )
        assert add_ip.status_code == 200
        ip_id = add_ip.json()["item"]["id"]

        listed = httpx.get(f"{base_url}/ip-library", timeout=5.0).json()
        assert any(it["id"] == ip_id for it in listed["items"])

        deleted = httpx.delete(f"{base_url}/ip-library/{ip_id}", timeout=5.0)
        assert deleted.status_code == 200 and deleted.json()["ok"] is True
    finally:
        daemon.stop()
