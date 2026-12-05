"""Tests for FFmpeg composer: mixed AI + motion mastering, loudnorm, BGM ducking, ASS/SRT & chapter incremental caching."""

from __future__ import annotations

from pathlib import Path

from composer import SubtitleSegment, compose_project_video, generate_ass, probe_media
from motion_renderer import render_motion_card
from tests.conftest import make_real_mp4, make_real_wav


def test_ass_vertical_9_16_douyin_safe_zone(tmp_path: Path) -> None:
    ass_path = generate_ass(
        [SubtitleSegment(start=0.2, end=2.5, text="99.9%纯钛内胆，限时到手只要179！")],
        tmp_path / "vertical.ass",
        width=1080,
        height=1920,
        aspect_ratio="9:16",
    )
    content = ass_path.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content
    # MarginV = int(1920 * 0.22) = 422 clears Douyin bottom caption zone
    assert ",422,1" in content
    assert "99.9%纯钛内胆" in content


def test_compose_mixed_multichapter_incremental_and_deliverables(tmp_path: Path) -> None:
    pdir = tmp_path / "chicken_rabbit"
    takes = pdir / "takes"
    takes.mkdir(parents=True, exist_ok=True)

    # 2 simulated AI clips (24fps 720p) + 2 real 60fps 1080p motion cards
    ai1 = make_real_mp4(takes / "s01.mp4", width=1280, height=720, fps=24, duration=1.1, freq=330)
    ai2 = make_real_mp4(takes / "s03.mp4", width=1280, height=720, fps=24, duration=1.1, freq=440)
    m1 = takes / "s02_motion.mp4"
    m2 = takes / "s04_motion.mp4"
    render_motion_card(
        template="formula_steps",
        payload={"title": "第一步推导", "steps": ["35 × 2 = 70"]},
        output_path=m1,
        duration=1.0,
        aspect_ratio="16:9",
        resolution="1080p",
        fps=60,
    )
    render_motion_card(
        template="quiz_recap",
        payload={"question": "考考你", "answer": "兔子12只", "recap": "抬脚法秒解"},
        output_path=m2,
        duration=1.0,
        aspect_ratio="16:9",
        resolution="1080p",
        fps=60,
    )

    bgm = make_real_wav(pdir / "assets" / "bgm.wav", duration=2.0, freq=220)
    cloned_voice = make_real_wav(pdir / "assets" / "voice_s02.wav", duration=1.2, freq=600)

    project = {
        "project_id": "chicken_rabbit",
        "slug": "chicken_rabbit",
        "title": "鸡兔同笼两章课程",
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "第1章：情境引入",
                "shots": [
                    {"shot_id": "s01", "dialogue": "农场里有35个头、94只脚。", "active_take_index": 0, "takes": [{"local_video_path": str(ai1)}]},
                    {"shot_id": "s02", "dialogue": "吹哨齐抬两只脚！", "external_audio_path": str(cloned_voice), "active_take_index": 0, "takes": [{"local_video_path": str(m1)}]},
                ],
            },
            {
                "chapter_id": "ch02",
                "title": "第2章：口诀总结",
                "shots": [
                    {"shot_id": "s03", "dialogue": "兔子有12只，小鸡有23只。", "active_take_index": 0, "takes": [{"local_video_path": str(ai2)}]},
                    {"shot_id": "s04", "dialogue": "记住口诀三秒解鸡兔同笼！", "active_take_index": 0, "takes": [{"local_video_path": str(m2)}]},
                ],
            },
        ],
    }

    first = compose_project_video(
        project=project,
        project_dir=pdir,
        fps=30,
        bgm_path=bgm,
        enable_loudnorm=True,
        burn_subtitles=True,
        export_chapter_packs=True,
    )

    assert Path(first["subtitled_mp4"]).exists()
    assert Path(first["clean_mp4"]).exists()
    assert Path(first["srt_path"]).exists()
    assert Path(first["ass_path"]).exists()
    assert first["subtitles_burned"] is True
    assert len(first["chapter_pack"]) == 2
    assert first["chapters_rebuilt"] == ["ch01", "ch02"]
    assert first["chapters_reused"] == []
    assert "农场里有35个头" in Path(first["srt_path"]).read_text(encoding="utf-8")

    # Verify normalized output video stream + MP4 chapter bookmarks via ffprobe
    master_info = probe_media(Path(first["subtitled_mp4"]))
    assert master_info["width"] == 1920
    assert master_info["height"] == 1080
    assert abs(master_info["fps"] - 30.0) < 0.5
    assert master_info["has_audio"] is True
    assert master_info["sample_rate"] == 48000
    assert master_info["duration"] >= 3.8
    assert len(master_info["chapters"]) == 2

    # Replace ONLY a shot in Chapter 2 -> Chapter 1 MUST be incrementally reused!
    ai2_v2 = make_real_mp4(takes / "s03_take2.mp4", width=1280, height=720, fps=24, duration=1.3, freq=500)
    project["chapters"][1]["shots"][0]["takes"].append({"local_video_path": str(ai2_v2)})
    project["chapters"][1]["shots"][0]["active_take_index"] = 1

    second = compose_project_video(
        project=project,
        project_dir=pdir,
        fps=30,
        bgm_path=None,
        enable_loudnorm=True,
        burn_subtitles=True,
        export_chapter_packs=True,
    )
    assert second["chapters_reused"] == ["ch01"]
    assert second["chapters_rebuilt"] == ["ch02"]
