"""Comprehensive tests for deep audit fixes, security hardening, FFmpeg edge cases, AI fluency & new features."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from aitoken_client import AiTokenClient
from auth_store import AuthStore, BrowserAuthManager
from avt_server import AVTStudioApp
from composer import (
    PLATFORM_PRESETS,
    SubtitleSegment,
    compose_animatic_preview,
    compose_project_video,
    generate_vtt,
    normalize_clip,
    paginate_subtitle_segments,
    probe_media,
)
from errors import cleanup_stale_tmp_files
from media_daemon import MediaDaemon
from motion_renderer import render_motion_card, resolve_ffmpeg_bin, wrap_text
from PIL import Image, ImageDraw
from redaction import RedactingFilter, redact_text
from tests.conftest import MockAiTokenGateway, make_real_mp4, make_real_wav, make_test_png_bytes


def _parse_resp(contents: list) -> dict:
    return json.loads(contents[0].text)


def _make_silent_mp4(dest: Path, *, width: int = 854, height: int = 480, fps: int = 18, duration: float = 1.0) -> Path:
    """Create a real video-only MP4 with NO audio track and odd fps to test anullsrc + CFR normalization."""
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
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(dest),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dest


# ---------------------------------------------------------------------------
# 1. Security & Redaction Hardening Tests
# ---------------------------------------------------------------------------


def test_redaction_covers_tracebacks_url_queries_and_underscore_prefixes() -> None:
    text = "prefix_sk-cn-hidden99887766 https://api.example.com?api_key=supersecret1234&token=abc999888"
    scrubbed = redact_text(text)
    assert "hidden99887766" not in scrubbed
    assert "supersecret1234" not in scrubbed
    assert "abc999888" not in scrubbed

    # Verify exception traceback redaction in RedactingFilter
    try:
        raise RuntimeError("Upstream failed with Bearer sk-cn-traceleak999999")
    except RuntimeError:
        import sys

        rec = logging.LogRecord(
            name="avt.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Boom",
            args=(),
            exc_info=sys.exc_info(),
        )
    flt = RedactingFilter()
    assert flt.filter(rec) is True
    assert rec.exc_text is not None
    assert "traceleak999999" not in rec.exc_text
    assert "***REDACTED***" in rec.exc_text


def test_loopback_auth_replay_protection_and_cors_whitelist(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "data")
    mgr = BrowserAuthManager(store, default_ttl_seconds=30)
    try:
        sess = mgr.start_session(station="cn")
        qs = parse_qs(urlparse(sess["auth_url"]).query)
        state = qs["state"][0]
        cb_url = sess["callback_url"]

        # Disallowed external Origin does not receive ACAO
        opt_bad = httpx.options(cb_url, headers={"Origin": "https://evil.example"}, timeout=5.0)
        assert "access-control-allow-origin" not in opt_bad.headers

        # Official cn.aitoken.tools Origin IS allowed
        opt_ok = httpx.options(cb_url, headers={"Origin": "https://cn.aitoken.tools"}, timeout=5.0)
        assert opt_ok.headers.get("access-control-allow-origin") == "https://cn.aitoken.tools"

        # First valid callback succeeds
        r1 = httpx.post(cb_url, json={"state": state, "api_key": "sk-cn-firstkey12345678"}, timeout=5.0)
        assert r1.status_code == 200

        # Immediate replay before server shuts down MUST be rejected (409) or connection refused
        try:
            r2 = httpx.post(cb_url, json={"state": state, "api_key": "sk-cn-secondkey87654321"}, timeout=2.0)
            assert r2.status_code == 409
        except httpx.ConnectError:
            pass
        assert store.get_api_key("cn") == "sk-cn-firstkey12345678"
    finally:
        mgr.close_all()


def test_media_daemon_blocks_arbitrary_project_dir_upload_and_evil_cors(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "allowed_proj"
    proj_dir.mkdir(parents=True)
    outside_dir = tmp_path / "outside_secret"
    outside_dir.mkdir(parents=True)

    daemon = MediaDaemon(data_dir, allowed_roots=[proj_dir])
    base_url = daemon.start()
    try:
        # 1. Uploading with unauthorized project_dir MUST return 403 and NOT register root
        resp = httpx.post(
            f"{base_url}/upload",
            data={"project_dir": str(outside_dir), "target": "project"},
            files={"file": ("evil.png", make_test_png_bytes(100, 100), "image/png")},
            timeout=5.0,
        )
        assert resp.status_code == 403
        assert not (outside_dir / "assets").exists()

        # 2. Prefix token collision MUST return 403
        bad_prefix = httpx.get(f"{daemon.origin}/s/{daemon.session_token}extra/health", timeout=5.0)
        assert bad_prefix.status_code == 403

        # 3. External website Origin rejected on OPTIONS preflight
        evil_opt = httpx.options(f"{base_url}/health", headers={"Origin": "https://evil.com"}, timeout=5.0)
        assert evil_opt.status_code == 403

        # 4. Sandboxed MCP App iframe (Origin: null) is permitted
        iframe_ok = httpx.get(f"{base_url}/health", headers={"Origin": "null"}, timeout=5.0)
        assert iframe_ok.status_code == 200
        assert iframe_ok.headers.get("access-control-allow-origin") == "null"

        # 5. Crop-compare returns both crop and blur_pad previews side-by-side
        img_p = proj_dir / "item.png"
        img_p.write_bytes(make_test_png_bytes(600, 1000))
        cmp_resp = httpx.post(
            f"{base_url}/crop-compare",
            json={"local_path": str(img_p), "aspect_ratio": "16:9"},
            timeout=5.0,
        )
        assert cmp_resp.status_code == 200
        cj = cmp_resp.json()
        assert cj["ok"] is True
        assert Path(cj["crop"]["local_path"]).exists()
        assert Path(cj["blur_pad"]["local_path"]).exists()
    finally:
        daemon.stop()


# ---------------------------------------------------------------------------
# 2. FFmpeg Edge Cases: Audio-less clips, Heterogeneous FPS/Res, Pagination, VTT & Presets
# ---------------------------------------------------------------------------


def test_ffmpeg_silent_clip_heterogeneous_vtt_pagination_and_platform_preset(tmp_path: Path) -> None:
    pdir = tmp_path / "edge_proj"
    takes = pdir / "takes"
    takes.mkdir(parents=True)

    # Clip 1: NO audio stream, 480p @ 18fps
    silent_clip = _make_silent_mp4(takes / "s01_silent.mp4", width=854, height=480, fps=18, duration=1.0)
    assert probe_media(silent_clip)["has_audio"] is False

    # Clip 2: With audio, 720p @ 24fps
    audio_clip = make_real_mp4(takes / "s02_audio.mp4", width=1280, height=720, fps=24, duration=1.2)

    # Verify normalize_clip injects stereo 48kHz audio on silent clip
    norm_silent = normalize_clip(silent_clip, takes / "s01_norm.mp4", width=1080, height=1920, fps=30)
    ns_info = probe_media(norm_silent)
    assert ns_info["has_audio"] is True
    assert ns_info["sample_rate"] == 48000
    assert ns_info["width"] == 1080 and ns_info["height"] == 1920

    # Verify mixed CJK/English word-aware wrapping never breaks "Antigravity" mid-word
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    from motion_renderer import load_font

    wrapped = wrap_text(dummy, "欢迎使用 Antigravity Video Studio 极速创作", load_font(36, bold=True), 340)
    assert all("Antigrav" not in ln or "Antigravity" in ln for ln in wrapped)

    # Verify long subtitle auto-pagination splits cleanly across time
    long_seg = SubtitleSegment(
        start=0.0,
        end=8.0,
        text="大家好，今天我们用 Antigravity Video Studio 来一步步拆解鸡兔同笼问题，首先假设所有小动物同时抬起两只脚，看看地上还剩多少只脚！",
    )
    paged = paginate_subtitle_segments([long_seg], is_vertical=True)
    assert len(paged) >= 2
    assert paged[0].start == 0.0
    assert abs(paged[-1].end - 8.0) < 0.05

    # Verify VTT export format
    vtt_file = generate_vtt(paged, tmp_path / "demo.vtt")
    vtt_text = vtt_file.read_text(encoding="utf-8")
    assert vtt_text.startswith("WEBVTT")
    assert "-->" in vtt_text

    # Full compose with silent + audio clips + douyin_9x16 preset + mono/short BGM + cover.jpg
    bgm = make_real_wav(pdir / "assets" / "short_bgm.wav", duration=0.8, freq=260)
    project = {
        "project_id": "edge_proj",
        "slug": "edge_proj",
        "title": "边缘鲁棒性验证片",
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "混合测试章",
                "shots": [
                    {
                        "shot_id": "s01",
                        "dialogue": "这是一个无音轨素材测试，同时验证长字幕自动分页与安全区避让效果，确保绝不截断文字！",
                        "active_take_index": 0,
                        "takes": [{"local_video_path": str(silent_clip)}],
                    },
                    {
                        "shot_id": "s02",
                        "dialogue": "第二镜带原生音轨并叠加 BGM 人声闪避。",
                        "active_take_index": 0,
                        "takes": [{"local_video_path": str(audio_clip)}],
                    },
                ],
            }
        ],
    }

    deliv = compose_project_video(
        project=project,
        project_dir=pdir,
        bgm_path=bgm,
        platform_preset="douyin_9x16",
    )
    assert deliv["platform_preset"] == "douyin_9x16"
    assert Path(deliv["subtitled_mp4"]).exists()
    assert Path(deliv["srt_path"]).exists()
    assert Path(deliv["vtt_path"]).exists()
    assert deliv["cover_jpg"] and Path(deliv["cover_jpg"]).exists()
    info = probe_media(Path(deliv["subtitled_mp4"]))
    assert info["width"] == 1080 and info["height"] == 1920
    assert info["has_audio"] is True
    # Ensure _sub_pngs temp directory is cleaned up
    assert not (pdir / "exports" / "_sub_pngs").exists()


# ---------------------------------------------------------------------------
# 3. AI Agent Fluency: avt_doctor, validate_storyboard, $0 Animatic, Ledger, Errors, Concurrency
# ---------------------------------------------------------------------------


async def test_doctor_validator_animatic_ledger_reorder_chain_and_self_healing_errors(
    mock_gateway: MockAiTokenGateway,
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    app = AVTStudioApp(
        data_dir=data_dir,
        projects_root=tmp_path / "projects",
        start_media_daemon=True,
    )
    app.client = AiTokenClient(app.auth_store, cache_dir=data_dir, transport=mock_gateway.transport())

    try:
        # 1. Structured self-healing error when calling unknown tool or missing project
        err_missing = _parse_resp(await app.handle_tool_call("avt_cost_ledger", {"project_id": "nonexistent"}))
        assert err_missing["ok"] is False
        assert err_missing["error_code"] == "PROJECT_NOT_FOUND"
        assert err_missing["retryable"] is False
        assert err_missing["fix_hint"] and err_missing["next_action"]

        # 2. Save key & run avt_doctor with live mock connectivity test
        await app.handle_tool_call("app_save_api_key", {"api_key": "sk-cn-doctortest12345678"})
        # Plant a stale tmp file and verify auto_cleanup_tmp cleans it
        stale = data_dir / ".orphan.tmp"
        stale.write_text("stale", encoding="utf-8")

        doc = _parse_resp(await app.handle_tool_call("avt_doctor", {"test_connectivity": True, "auto_cleanup_tmp": True}))
        assert doc["ok"] is True
        assert doc["failed"] == 0
        assert not stale.exists()
        assert any(c["id"] == "ffmpeg" and c["status"] == "pass" for c in doc["checks"])
        assert any(c["id"] == "aitoken_auth" and c["status"] == "pass" for c in doc["checks"])

        # 3. Create project with a deliberate reference_audio without visual input -> validator catches it BEFORE spend!
        created = _parse_resp(
            await app.handle_tool_call(
                "avt_create_project",
                {
                    "title": "审计全功能验证短片",
                    "track": "ecommerce",
                    "aspect_ratio": "9:16",
                    "resolution": "720p",
                    "budget_limit": 20.0,
                    "anchors": [
                        {"anchor_id": "voice_only", "name": "纯音频锚点", "asset_type": "audio", "asset_id": "asset_aud_1"}
                    ],
                    "chapters": [
                        {
                            "chapter_id": "ch01",
                            "title": "第1章",
                            "shots": [
                                {
                                    "shot_id": "s01",
                                    "title": "开场钩子",
                                    "kind": "ai_video",
                                    "duration": 2,
                                    "draft": True,
                                    "anchor_ids": ["voice_only"],
                                    "action_prompt": "展示纯钛保温杯在晨光下旋转",
                                    "dialogue": "羽量纯钛保温杯，比手机还轻！",
                                },
                                {
                                    "shot_id": "s02",
                                    "title": "卖点卡",
                                    "kind": "motion_card",
                                    "duration": 1.2,
                                    "motion_template": "spec_callout",
                                    "dialogue": "99.9% 医用级纯钛内胆。",
                                    "motion_payload": {"title": "核心卖点", "specs": ["99.9%纯钛", "仅185g"]},
                                },
                            ],
                        }
                    ],
                },
            )
        )
        assert created["ok"] is True
        pid = created["project_id"]
        assert created["validation"]["valid"] is False
        assert any(e["code"] == "REQUIRES_VISUAL_INPUT" for e in created["validation"]["blocking_errors"])

        # Fix shot s01 by removing voice_only and adding a local anchor image
        hero_img = tmp_path / "hero_cup.png"
        hero_img.write_bytes(make_test_png_bytes(600, 900))
        prep = _parse_resp(
            await app.handle_tool_call(
                "avt_prepare_anchor",
                {
                    "project_id": pid,
                    "anchor_id": "cup_img",
                    "name": "纯钛杯实拍图",
                    "local_path": str(hero_img),
                    "upload_to_cloud": False,
                },
            )
        )
        assert prep["ok"] is True

        upd = _parse_resp(
            await app.handle_tool_call(
                "avt_update_shot",
                {"project_id": pid, "shot_id": "s01", "updates": {"anchor_ids": ["cup_img"], "duration": 5}},
            )
        )
        assert upd["ok"] is True

        val2 = _parse_resp(await app.handle_tool_call("avt_validate_storyboard", {"project_id": pid}))
        assert val2["validation"]["valid"] is True

        # 4. Zero-cost $0 Animatic rough-cut preview BEFORE spending any video credits!
        anim = _parse_resp(await app.handle_tool_call("avt_preview_animatic", {"project_id": pid, "resolution": "480p"}))
        assert anim["ok"] is True
        assert anim["animatic"]["cost"] == 0.0
        assert Path(anim["animatic"]["animatic_mp4"]).exists()
        assert Path(anim["animatic"]["srt_path"]).exists()
        assert Path(anim["animatic"]["vtt_path"]).exists()
        assert mock_gateway.requests[-1]["path"] != "/v1/videos/generations"

        # 5. Dry-run simulation logs simulated ledger entries with $0 real spend
        dry = _parse_resp(await app.handle_tool_call("avt_run_shots", {"project_id": pid, "dry_run": True}))
        assert dry["ok"] is True
        assert dry["run"]["dry_run"] is True
        assert dry["run"]["charged_amount"] == 0.0

        # 6. Real run + force_reroll + star-lock + reorder + extract cover + chain last frame
        orig_poll = app.client.poll_video_generation

        async def fast_poll(task_id: str, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["poll_interval"] = 0.01
            return await orig_poll(task_id, **kwargs)

        app.client.poll_video_generation = fast_poll  # type: ignore[method-assign]

        run1 = _parse_resp(await app.handle_tool_call("avt_run_shots", {"project_id": pid}))
        assert run1["ok"] is True
        assert run1["run"]["succeeded"] == 2

        # force_reroll generates Take #2 on s01
        reroll = _parse_resp(
            await app.handle_tool_call("avt_run_shots", {"project_id": pid, "shot_ids": ["s01"], "force_reroll": True})
        )
        assert reroll["ok"] is True
        assert len(reroll["project"]["chapters"][0]["shots"][0]["takes"]) == 2

        # Star-lock Take #1
        star = _parse_resp(await app.handle_tool_call("app_toggle_take_star", {"project_id": pid, "shot_id": "s01", "take_number": 1}))
        assert star["ok"] is True
        assert star["shot"]["takes"][0]["starred"] is True
        assert star["shot"]["active_take_index"] == 0

        # Extract HD cover frame
        cov = _parse_resp(await app.handle_tool_call("avt_extract_frame", {"project_id": pid, "shot_id": "s01", "action": "cover", "timestamp": 0.2}))
        assert cov["ok"] is True
        assert Path(cov["cover_jpg"]).exists()

        # Chain tail frame of s01 to s02
        ch_res = _parse_resp(await app.handle_tool_call("avt_extract_frame", {"project_id": pid, "shot_id": "s01", "action": "chain_to_next"}))
        assert ch_res["ok"] is True
        assert ch_res["chained"]["target_shot_id"] == "s02"
        assert Path(ch_res["chained"]["last_frame_path"]).exists()

        # Reorder shots (move s02 up -> s02 becomes #01)
        reord = _parse_resp(await app.handle_tool_call("app_reorder_shots", {"project_id": pid, "move_shot_id": "s02", "direction": "up"}))
        assert reord["ok"] is True
        assert reord["project"]["chapters"][0]["shots"][0]["shot_id"] == "s02"

        # Verify Cost Ledger recorded animatic_dry_run, motion_card, and 2 ai_video takes!
        led = _parse_resp(await app.handle_tool_call("avt_cost_ledger", {"project_id": pid}))
        assert led["ok"] is True
        cl = led["cost_ledger"]
        assert cl["entry_count"] >= 4
        assert cl["total_charged"] > 0
        assert cl["simulated_dry_runs"] >= 2

        # Security: app_bind_uploaded_anchor MUST reject paths outside allowed roots
        bad_bind = _parse_resp(
            await app.handle_tool_call(
                "app_bind_uploaded_anchor",
                {"project_id": pid, "local_path": "/etc/hosts", "name": "sneaky"},
            )
        )
        assert bad_bind["ok"] is False
        assert bad_bind["error_code"] == "PATH_NOT_ALLOWED"
    finally:
        app.close()


async def test_concurrent_budget_floor_race_protection(
    mock_gateway: MockAiTokenGateway,
    tmp_path: Path,
) -> None:
    """Verify concurrent workers NEVER breach min_balance_floor simultaneously."""
    data_dir = tmp_path / "data"
    app = AVTStudioApp(
        data_dir=data_dir,
        projects_root=tmp_path / "projects",
        start_media_daemon=False,
    )
    # Balance = 20.50, floor = 20.00, each 10s 480p shot est = 0.25 -> at most 2 shots fit (0.50), 3rd MUST pause!
    mock_gateway.balance_cny = 20.50
    app.client = AiTokenClient(app.auth_store, cache_dir=data_dir, transport=mock_gateway.transport())
    app.auth_store.save_api_key("sk-cn-racetest12345678")
    app.budget_guard.update_config(min_balance_floor=20.0, default_project_budget=100.0, currency="CNY")

    orig_poll = app.client.poll_video_generation

    async def fast_poll(task_id: str, **kwargs):  # type: ignore[no-untyped-def]
        kwargs["poll_interval"] = 0.01
        return await orig_poll(task_id, **kwargs)

    app.client.poll_video_generation = fast_poll  # type: ignore[method-assign]

    try:
        created = _parse_resp(
            await app.handle_tool_call(
                "avt_create_project",
                {
                    "title": "并发余额水位竞态测试",
                    "budget_limit": 100.0,
                    "chapters": [
                        {
                            "chapter_id": "ch01",
                            "title": "Ch1",
                            "shots": [
                                {"shot_id": f"s{i:02d}", "title": f"Shot {i}", "kind": "ai_video", "duration": 10, "draft": True, "action_prompt": "test"}
                                for i in range(1, 5)
                            ],
                        }
                    ],
                },
            )
        )
        run_res = _parse_resp(
            await app.handle_tool_call(
                "avt_run_shots",
                {"project_id": created["project_id"], "concurrency": 4},
            )
        )
        assert run_res["ok"] is True
        statuses = [r["status"] for r in run_res["run"]["results"]]
        assert statuses.count("paused_budget") >= 2
        assert statuses.count("succeeded") <= 2
    finally:
        app.close()


async def test_v030_list_projects_auto_animatic_and_compact_recommendations(tmp_path: Path) -> None:
    """Verify v0.3.0 AI ergonomics: avt_list_projects disk discovery, auto_animatic 1-call pre-vis & recommended_next_step."""
    data_dir = tmp_path / "data"
    projects_root = tmp_path / "projects"
    app = AVTStudioApp(
        data_dir=data_dir,
        projects_root=projects_root,
        start_media_daemon=False,
    )
    try:
        # 1. Empty workspace listing returns clean recommended_next_step
        empty_list = _parse_resp(await app.handle_tool_call("avt_list_projects", {}))
        assert empty_list["ok"] is True
        assert empty_list["count"] == 0
        assert "avt_create_project" in empty_list["recommended_next_step"]

        # 2. Seed an unregistered project directly on disk inside projects_root to test cross-session discovery
        disk_dir = projects_root / "unregistered_cg"
        disk_dir.mkdir(parents=True)
        (disk_dir / "project.json").write_text(
            json.dumps(
                {
                    "project_id": "unregistered_cg",
                    "slug": "unregistered_cg",
                    "title": "深渊 Boss 过场",
                    "track": "game_cg",
                    "aspect_ratio": "21:9",
                    "charged_amount": 3.45,
                    "updated_at": "2026-12-01T08:00:00Z",
                    "chapters": [{"chapter_id": "ch01", "title": "Act I", "shots": [{"shot_id": "s01", "status": "succeeded"}]}],
                }
            ),
            encoding="utf-8",
        )

        # 3. Single-call avt_create_project(..., auto_animatic=True) creates + validates + builds $0 Animatic MP4
        created = _parse_resp(
            await app.handle_tool_call(
                "avt_create_project",
                {
                    "title": "鸡兔同笼一镜直达预演",
                    "slug": "edu_auto_anim",
                    "track": "education",
                    "aspect_ratio": "16:9",
                    "auto_animatic": True,
                    "animatic_resolution": "480p",
                    "chapters": [
                        {
                            "chapter_id": "ch01",
                            "title": "第1章",
                            "shots": [
                                {
                                    "shot_id": "s01",
                                    "title": "公式板书",
                                    "kind": "motion_card",
                                    "duration": 1.2,
                                    "motion_template": "formula_steps",
                                    "dialogue": "全部抬起两只脚，剩下全是小兔子。",
                                    "motion_payload": {"title": "鸡兔同笼", "steps": ["35×2=70", "94-70=24"]},
                                }
                            ],
                        }
                    ],
                },
            )
        )
        assert created["ok"] is True
        assert "animatic" in created
        assert created["animatic"]["cost"] == 0.0
        assert Path(created["animatic"]["animatic_mp4"]).exists()
        assert "recommended_next_step" in created and "open_video_studio" in created["recommended_next_step"]

        # 4. avt_list_projects discovers both registered & disk-only projects with rich fields & track filter
        listed = _parse_resp(await app.handle_tool_call("avt_list_projects", {}))
        assert listed["ok"] is True
        assert listed["count"] == 2
        by_slug = {p["slug"]: p for p in listed["projects"]}
        assert "edu_auto_anim" in by_slug and "unregistered_cg" in by_slug
        assert by_slug["unregistered_cg"]["total_cost"] == 3.45
        assert by_slug["unregistered_cg"]["shot_count"] == 1
        assert by_slug["unregistered_cg"]["project_dir"] == str(disk_dir.resolve())

        cg_only = _parse_resp(await app.handle_tool_call("avt_list_projects", {"track": "game_cg"}))
        assert cg_only["count"] == 1
        assert cg_only["projects"][0]["slug"] == "unregistered_cg"

        # 5. avt_validate_storyboard includes recommended_next_step
        val = _parse_resp(await app.handle_tool_call("avt_validate_storyboard", {"project_id": "edu_auto_anim"}))
        assert val["ok"] is True
        assert val["validation"]["valid"] is True
        assert "recommended_next_step" in val

        # 6. Render the motion shot and verify avt_compose_video returns token-efficient summary + recommended_next_step
        await app.handle_tool_call("avt_render_motion_shot", {"project_id": "edu_auto_anim", "shot_id": "s01"})
        comp = _parse_resp(await app.handle_tool_call("avt_compose_video", {"project_id": "edu_auto_anim", "fps": 30}))
        assert comp["ok"] is True
        assert "project_summary" in comp
        assert "project" not in comp  # Compact for LLM token efficiency
        assert "recommended_next_step" in comp
        assert Path(comp["deliverables"]["subtitled_mp4"]).exists()
    finally:
        app.close()


def test_skill_tool_names_100pct_synced_and_launcher_smoke(tmp_path: Path) -> None:
    """Verify every tool referenced in skills/avt/SKILL.md is registered & model-visible, SKILL <= 150 lines, and launchers work."""
    import re

    repo_root = Path(__file__).resolve().parent.parent.parent
    app = AVTStudioApp(data_dir=tmp_path / "data", projects_root=tmp_path / "projects", start_media_daemon=False)
    try:
        tools = app.build_tool_list()
        model_visible = set()
        for t in tools:
            dumped = t.model_dump(by_alias=True)
            vis = ((dumped.get("_meta") or {}).get("ui") or {}).get("visibility")
            if vis is None or "model" in vis:
                model_visible.add(t.name)

        skill_text = (repo_root / "skills" / "avt" / "SKILL.md").read_text(encoding="utf-8")
        assert len(skill_text.splitlines()) <= 150, f"SKILL.md must stay <= 150 lines, got {len(skill_text.splitlines())}"
        mentioned = set(re.findall(r"`(avt_[a-z0-9_]+|open_video_studio)`", skill_text))
        assert len(mentioned) >= 18
        missing = mentioned - model_visible
        assert not missing, f"SKILL.md references non-model-visible or missing tools: {missing}"
        # Verify all 4 reference playbooks exist and are linked from SKILL.md
        for ref_name in ("track-education.md", "track-ecommerce.md", "track-game-cg.md", "prompt-recipes.md"):
            assert (repo_root / "skills" / "avt" / "references" / ref_name).exists(), f"Missing {ref_name}"
            assert ref_name in skill_text, f"SKILL.md should link {ref_name}"

        # Validate plugin.json & mcp_config.json
        pjson = json.loads((repo_root / "plugin.json").read_text(encoding="utf-8"))
        mjson = json.loads((repo_root / "mcp_config.json").read_text(encoding="utf-8"))
        assert pjson["name"] == "avt"
        assert (repo_root / pjson["logo"]).exists()
        assert "avt" in mjson["mcpServers"]

        # Smoke test install.sh --help & bin/avt-server --help
        r_inst = subprocess.run(["bash", str(repo_root / "install.sh"), "--help"], capture_output=True, text=True)
        assert r_inst.returncode == 0
        r_bin = subprocess.run(["bash", str(repo_root / "bin" / "avt-server"), "--help"], capture_output=True, text=True)
        assert r_bin.returncode == 0
        assert "--data_dir" in r_bin.stdout
    finally:
        app.close()

