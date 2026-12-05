"""Tests for AiTokenClient: Seedance adaptive crop, SHA256 cache, idempotency, draft upgrade & polling."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from aitoken_client import (
    AiTokenClient,
    crop_image_for_aspect,
    make_idempotency_key,
    prepare_video_request_payload,
)
from tests.conftest import MockAiTokenGateway, make_test_png_bytes


def test_crop_image_for_aspect_crop_and_blur_pad(tmp_path: Path) -> None:
    # Tall portrait image adapted to 16:9 via both crop and blur_pad
    src = tmp_path / "tall.png"
    src.write_bytes(make_test_png_bytes(600, 1200))

    cropped = crop_image_for_aspect(src, "16:9", mode="crop", output_path=tmp_path / "out_crop.png")
    with Image.open(cropped) as im:
        w, h = im.size
        assert abs((w / h) - (16 / 9)) < 0.02
        assert 300 <= min(w, h) and max(w, h) <= 6000
        assert w % 2 == 0 and h % 2 == 0

    padded = crop_image_for_aspect(src, "9:16", mode="blur_pad", output_path=tmp_path / "out_pad.png")
    with Image.open(padded) as im:
        w, h = im.size
        assert abs((w / h) - (9 / 16)) < 0.02
        assert 300 <= min(w, h) and max(w, h) <= 6000

    # Tiny image gets upscaled to meet Seedance >= 300px side minimum
    tiny = tmp_path / "tiny.png"
    tiny.write_bytes(make_test_png_bytes(160, 90))
    fixed = crop_image_for_aspect(tiny, "16:9", mode="crop", output_path=tmp_path / "out_tiny.png")
    with Image.open(fixed) as im:
        assert min(im.size) >= 300


def test_seedance_payload_validation_rules() -> None:
    # 1. Seedance first_frame forces ratio="adaptive"
    p1 = prepare_video_request_payload(
        prompt="product rotation",
        model="seedance-2.5",
        mode="first_frame",
        aspect_ratio="9:16",
        first_frame_asset_id="asset_0001",
    )
    assert p1["ratio"] == "adaptive"
    assert p1["first_frame_asset_id"] == "asset_0001"

    # 2. reference_audio without visual input MUST fail pre-flight
    with pytest.raises(ValueError, match="requires_visual_input"):
        prepare_video_request_payload(
            prompt="talking",
            model="seedance-2.5",
            mode="reference",
            reference_audio_asset_id="asset_audio_1",
        )

    # 3. reference_audio WITH visual reference passes cleanly
    p2 = prepare_video_request_payload(
        prompt="owl teacher speaks",
        model="seedance-2.5",
        mode="reference",
        reference_image_asset_ids=["asset_owl"],
        reference_audio_asset_id="asset_audio_1",
    )
    assert p2["reference_audio_asset_id"] == "asset_audio_1"
    assert p2["reference_image_asset_ids"] == ["asset_owl"]

    # 4. draft=True forces 480p; draft_task_id upgrades to 1080p
    p_draft = prepare_video_request_payload(prompt="test", draft=True, resolution="1080p")
    assert p_draft["draft"] is True
    assert p_draft["resolution"] == "480p"

    p_up = prepare_video_request_payload(prompt="test", draft_task_id="vid_0001", resolution="480p")
    assert "draft" not in p_up
    assert p_up["draft_task_id"] == "vid_0001"
    assert p_up["resolution"] == "1080p"

    # 5. Deterministic idempotency key
    assert make_idempotency_key("proj1", "s01", 1) == make_idempotency_key("proj1", "s01", 1)
    assert make_idempotency_key("proj1", "s01", 1) != make_idempotency_key("proj1", "s01", 2)


async def test_sha256_dedup_upload_and_video_lifecycle(
    mock_client: AiTokenClient,
    mock_gateway: MockAiTokenGateway,
    tmp_path: Path,
) -> None:
    # Quota & dynamic model catalog
    quota = await mock_client.get_quota()
    assert quota["currency"] == "CNY"
    assert quota["available_balance"] == 186.40

    models = await mock_client.list_models()
    assert any(m["id"] == "seedance-2.5" for m in models)

    # Upload anchor twice -> only 1 upstream /v1/uploads call thanks to SHA256 cache!
    img_path = tmp_path / "hero.png"
    img_path.write_bytes(make_test_png_bytes(640, 360))
    first = await mock_client.upload_and_register_asset(img_path, asset_type="image", poll_interval=0.01)
    assert first["status"] == "available"
    assert first["reused_from_cache"] is False
    assert mock_gateway.upload_calls == 1

    second = await mock_client.upload_and_register_asset(img_path, asset_type="image", poll_interval=0.01)
    assert second["asset_id"] == first["asset_id"]
    assert second["reused_from_cache"] is True
    assert mock_gateway.upload_calls == 1

    # Image generation writes decoded PNG to disk
    gen_img = tmp_path / "gen.png"
    img_res = await mock_client.generate_image(prompt="cute owl professor", output_path=gen_img)
    assert gen_img.exists() and gen_img.stat().st_size > 100
    assert img_res["sha256"]

    # Video generation -> poll (survives submitting + 429 Retry-After) -> dual download
    payload = prepare_video_request_payload(
        prompt="owl blows whistle",
        model="seedance-2.5",
        mode="first_frame",
        first_frame_asset_id=first["asset_id"],
        draft=True,
    )
    idem = make_idempotency_key("p1", "s01", 1)
    sub = await mock_client.submit_video_generation(payload, idempotency_key=idem)
    tid = sub["id"]
    assert mock_gateway.video_tasks[tid]["idempotency_key"] == idem

    final = await mock_client.poll_video_generation(tid, poll_interval=0.01)
    assert final["status"] == "succeeded"
    assert final["resolution"] == "480p"

    dl = await mock_client.download_task_outputs(final, dest_dir=tmp_path / "takes", stem="s01_take1")
    assert dl["local_video_path"] and Path(dl["local_video_path"]).stat().st_size > 1000
    assert dl["local_last_frame_path"] and Path(dl["local_last_frame_path"]).stat().st_size > 100

    # Subtitle eraser endpoint
    erased = await mock_client.erase_video_subtitle(asset_id=first["asset_id"])
    assert erased["ok"] is True
