"""Real Pillow + FFmpeg 60fps rendering & ffprobe validation for all 6 motion card templates."""

from __future__ import annotations

from pathlib import Path

import pytest

from composer import probe_media
from motion_renderer import SUPPORTED_TEMPLATES, render_motion_card
from tests.conftest import make_test_png_bytes


@pytest.mark.parametrize(
    ("template", "aspect_ratio", "expected_w", "expected_h", "payload"),
    [
        (
            "formula_steps",
            "16:9",
            1920,
            1080,
            {
                "badge": "抬脚法 · 分步推导",
                "title": "鸡兔同笼：35个头 94只脚",
                "steps": [
                    {"expr": "① 35 × 2 = 70 (抬起脚)", "note": "小鸡 0 脚着地"},
                    {"expr": "② 94 - 70 = 24 (剩下脚)", "note": "全是兔子后腿"},
                    {"expr": "③ 24 ÷ 2 = 12 (只兔子)", "note": "小鸡 = 35 - 12 = 23"},
                ],
                "takeaway": "吹哨齐抬两只脚，剩脚除二得兔子！",
            },
        ),
        (
            "concept_diagram",
            "16:9",
            1920,
            1080,
            {
                "title": "牛顿第一定律图谱",
                "subtitle": "惯性的本质",
                "nodes": [
                    {"title": "合外力为零", "detail": "保持静止或匀速直线运动"},
                    {"title": "惯性大小", "detail": "只由质量决定"},
                ],
            },
        ),
        (
            "quiz_recap",
            "16:9",
            1920,
            1080,
            {
                "question": "20个头、54只脚，有几只小兔子？",
                "answer": "(54 - 40) ÷ 2 = 7 只兔子",
                "recap": "总脚减假设，差额除腿差！",
            },
        ),
        (
            "spec_callout",
            "9:16",
            1080,
            1920,
            {
                "brand": "TI-LITE 纯钛旗舰",
                "title": "羽量级纯钛保温杯",
                "specs": ["99.9%纯钛抑菌内胆", "仅重185g", "24小时长效锁温"],
            },
        ),
        (
            "price_cta",
            "9:16",
            1080,
            1920,
            {
                "headline": "直播间限时直降",
                "original_price": "¥299",
                "deal_price": "¥179",
                "perks": ["顺丰包邮", "30天无忧退换"],
                "cta_text": "点击下方小黄车立即抢购 →",
            },
        ),
        (
            "cinematic_title",
            "21:9",
            2520,
            1080,
            {
                "chapter_label": "ACT I · THE ECLIPSE",
                "title": "苍穹坠落之夜",
                "subtitle": "深渊领主 阿尔托斯",
                "dialogue": "“凡人，你们惊扰了沉睡千年的灰烬。”",
            },
        ),
    ],
)
def test_render_all_six_templates_1080p_60fps_with_ffprobe(
    tmp_path: Path,
    template: str,
    aspect_ratio: str,
    expected_w: int,
    expected_h: int,
    payload: dict,
) -> None:
    assert template in SUPPORTED_TEMPLATES
    pay = dict(payload)
    if template in ("concept_diagram", "spec_callout"):
        img_p = tmp_path / f"{template}_embed.png"
        img_p.write_bytes(make_test_png_bytes(420, 420, (56, 189, 248)))
        pay["image_path"] = str(img_p)

    out_mp4 = tmp_path / f"{template}.mp4"
    res = render_motion_card(
        template=template,
        payload=pay,
        output_path=out_mp4,
        duration=1.2,
        aspect_ratio=aspect_ratio,
        resolution="1080p",
        fps=60,
    )
    assert out_mp4.exists()
    assert res["cost"] == 0.0

    info = probe_media(out_mp4)
    assert info["width"] == expected_w
    assert info["height"] == expected_h
    assert abs(info["fps"] - 60.0) < 0.5
    assert info["video_codec"] == "h264"
    assert info["pix_fmt"] == "yuv420p"
    assert info["has_audio"] is True
    assert 1.0 <= info["duration"] <= 1.5
