"""Pure-code 60fps vector-crisp motion graphics renderer (Pillow + FFmpeg pipe).

Zero API cost, 100% accurate CJK typography & formulas across 6 commercial templates:
  - Education:   formula_steps, concept_diagram, quiz_recap
  - E-commerce:  spec_callout, price_cta
  - Game CG:     cinematic_title
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

# Priority list of crisp CJK fonts on macOS & Linux.
CJK_FONT_CANDIDATES: list[str] = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

RESOLUTION_PRESETS: dict[tuple[str, str], tuple[int, int]] = {
    ("16:9", "1080p"): (1920, 1080),
    ("16:9", "720p"): (1280, 720),
    ("16:9", "480p"): (854, 480),
    ("9:16", "1080p"): (1080, 1920),
    ("9:16", "720p"): (720, 1280),
    ("9:16", "480p"): (480, 854),
    ("21:9", "1080p"): (2520, 1080),
    ("21:9", "720p"): (1680, 720),
    ("1:1", "1080p"): (1080, 1080),
}

SUPPORTED_TEMPLATES = (
    "formula_steps",
    "concept_diagram",
    "quiz_recap",
    "spec_callout",
    "price_cta",
    "cinematic_title",
)


def resolve_ffmpeg_bin(name: str = "ffmpeg") -> str:
    env_override = os.environ.get(f"AVT_{name.upper()}_BIN")
    if env_override and Path(env_override).exists():
        return env_override
    found = shutil.which(name)
    if found:
        return found
    for candidate in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", f"/usr/bin/{name}"):
        if Path(candidate).exists():
            return candidate
    raise FileNotFoundError(f"'{name}' binary not found. Please install FFmpeg (e.g. brew install ffmpeg).")


def find_cjk_font_path() -> str | None:
    for path in CJK_FONT_CANDIDATES:
        if Path(path).exists():
            return path
    return None


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = find_cjk_font_path()
    if font_path:
        # PingFang.ttc typically stores Semibold/Medium at index 2 or 3 on macOS, Regular at 0.
        indices = [2, 1, 0] if (bold and font_path.endswith(".ttc")) else [0]
        for idx in indices:
            try:
                return ImageFont.truetype(font_path, size=max(10, int(size)), index=idx)
            except Exception:
                continue
    return ImageFont.load_default()


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def ease_out_cubic(t: float) -> float:
    x = clamp(t)
    return 1.0 - (1.0 - x) ** 3


def ease_out_back(t: float) -> float:
    x = clamp(t)
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def ease_in_out_quad(t: float) -> float:
    x = clamp(t)
    return 2 * x * x if x < 0.5 else 1 - ((-2 * x + 2) ** 2) / 2


def lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    x = clamp(t)
    return (
        int(c1[0] + (c2[0] - c1[0]) * x),
        int(c1[1] + (c2[1] - c1[1]) * x),
        int(c1[2] + (c2[2] - c1[2]) * x),
    )


def make_vertical_gradient(
    width: int,
    height: int,
    top_rgb: tuple[int, int, int],
    bottom_rgb: tuple[int, int, int],
) -> Image.Image:
    """Fast vertical gradient rendered via 1px column stretched to full width."""
    strip = Image.new("RGB", (1, height))
    px = strip.load()
    denom = max(1, height - 1)
    for y in range(height):
        px[0, y] = lerp_color(top_rgb, bottom_rgb, y / denom)
    return strip.resize((width, height), Image.Resampling.BILINEAR)


def add_subtle_grid(img: Image.Image, spacing: int = 64, color: tuple[int, int, int, int] = (255, 255, 255, 12)) -> Image.Image:
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    for x in range(0, w, spacing):
        draw.line([(x, 0), (x, h)], fill=color, width=1)
    for y in range(0, h, spacing):
        draw.line([(0, y), (w, y)], fill=color, width=1)
    return Image.alpha_composite(base, overlay)


def draw_glow_orb(
    canvas: Image.Image,
    center: tuple[int, int],
    radius: int,
    rgb: tuple[int, int, int],
    alpha: int = 55,
) -> Image.Image:
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx, cy = center
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(rgb[0], rgb[1], rgb[2], alpha))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=max(16, radius // 2)))
    return Image.alpha_composite(canvas.convert("RGBA"), overlay)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text or "").split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for ch in paragraph:
            trial = current + ch
            bbox = draw.textbbox((0, 0), trial, font=font)
            if (bbox[2] - bbox[0]) <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = ch
        if current:
            lines.append(current)
    return lines or [""]


def draw_rounded_card(
    overlay: Image.Image,
    box: tuple[int, int, int, int],
    radius: int,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int] | None = None,
    width: int = 2,
) -> None:
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def resolve_dimensions(aspect_ratio: str = "16:9", resolution: str = "1080p") -> tuple[int, int]:
    dims = RESOLUTION_PRESETS.get((aspect_ratio, resolution))
    if dims:
        return dims
    if aspect_ratio == "9:16":
        return (1080, 1920)
    if aspect_ratio == "21:9":
        return (2520, 1080)
    if aspect_ratio == "1:1":
        return (1080, 1080)
    return (1920, 1080)


def _load_optional_image(path_str: str | None) -> Image.Image | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    try:
        return ImageOps.exif_transpose(Image.open(p)).convert("RGBA")
    except Exception:
        return None


def _build_background(template: str, width: int, height: int) -> Image.Image:
    if template == "formula_steps":
        bg = make_vertical_gradient(width, height, (10, 16, 32), (17, 29, 54))
        bg = add_subtle_grid(bg, spacing=max(48, width // 26), color=(148, 163, 184, 14))
        bg = draw_glow_orb(bg, (int(width * 0.16), int(height * 0.14)), int(min(width, height) * 0.28), (56, 189, 248), 42)
        bg = draw_glow_orb(bg, (int(width * 0.86), int(height * 0.85)), int(min(width, height) * 0.30), (249, 115, 22), 36)
        return bg
    if template == "concept_diagram":
        bg = make_vertical_gradient(width, height, (12, 20, 38), (15, 36, 48))
        bg = add_subtle_grid(bg, spacing=max(56, width // 24), color=(255, 255, 255, 10))
        bg = draw_glow_orb(bg, (int(width * 0.8), int(height * 0.18)), int(min(width, height) * 0.3), (16, 185, 129), 40)
        return bg
    if template == "quiz_recap":
        bg = make_vertical_gradient(width, height, (24, 16, 48), (12, 18, 36))
        bg = draw_glow_orb(bg, (int(width * 0.5), int(height * 0.2)), int(min(width, height) * 0.35), (139, 92, 246), 46)
        return bg
    if template == "spec_callout":
        bg = make_vertical_gradient(width, height, (14, 15, 22), (24, 20, 34))
        bg = draw_glow_orb(bg, (int(width * 0.5), int(height * 0.45)), int(min(width, height) * 0.38), (249, 115, 22), 48)
        bg = draw_glow_orb(bg, (int(width * 0.2), int(height * 0.18)), int(min(width, height) * 0.25), (99, 102, 241), 36)
        return bg
    if template == "price_cta":
        bg = make_vertical_gradient(width, height, (28, 11, 18), (15, 12, 24))
        bg = draw_glow_orb(bg, (int(width * 0.5), int(height * 0.42)), int(min(width, height) * 0.42), (249, 115, 22), 62)
        bg = draw_glow_orb(bg, (int(width * 0.85), int(height * 0.15)), int(min(width, height) * 0.25), (236, 72, 153), 46)
        return bg
    # cinematic_title
    bg = make_vertical_gradient(width, height, (6, 7, 11), (13, 14, 22))
    bg = draw_glow_orb(bg, (int(width * 0.5), int(height * 0.5)), int(min(width, height) * 0.34), (217, 119, 6), 34)
    return bg


def _render_frame_formula_steps(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    badge = str(payload.get("badge") or "核心公式分步推导")
    title = str(payload.get("title") or "数学推导板书")
    steps = list(payload.get("steps") or ["步骤 1：列出已知条件", "步骤 2：逐步消元计算", "步骤 3：得出最终结论"])
    takeaway = str(payload.get("takeaway") or "")

    pad_x = int(w * 0.065)
    top_y = int(h * 0.075)

    # Top badge & title fade-in
    head_t = ease_out_cubic(progress / 0.14)
    head_y_off = int((1.0 - head_t) * 24)
    a_head = int(255 * head_t)
    draw_rounded_card(
        ov,
        (pad_x, top_y + head_y_off, pad_x + int(w * 0.22), top_y + head_y_off + int(h * 0.045)),
        radius=12,
        fill=(249, 115, 22, int(48 * head_t)),
        outline=(251, 146, 60, int(190 * head_t)),
        width=2,
    )
    draw.text((pad_x + 18, top_y + head_y_off + int(h * 0.01)), badge, font=fonts["small_bold"], fill=(253, 186, 116, a_head))
    draw.text((pad_x, top_y + head_y_off + int(h * 0.06)), title, font=fonts["h1"], fill=(248, 250, 252, a_head))

    # Divider sweep line
    line_y = top_y + int(h * 0.145)
    line_w = int((w - pad_x * 2) * ease_out_cubic(progress / 0.18))
    draw.rectangle((pad_x, line_y, pad_x + line_w, line_y + 3), fill=(56, 189, 248, 190))

    # Steps sequential animation
    n = max(1, len(steps))
    avail_h = int(h * (0.62 if takeaway else 0.72))
    gap = int(h * 0.022)
    card_h = min(int(h * 0.155), (avail_h - gap * (n - 1)) // n)
    start_y = line_y + int(h * 0.035)

    step_span = 0.68 / n
    active_idx = min(n - 1, int(max(0.0, (progress - 0.10)) / max(0.05, step_span)))

    for i, step in enumerate(steps):
        st_start = 0.10 + i * step_span
        st_t = ease_out_cubic((progress - st_start) / 0.14)
        if st_t <= 0.001:
            continue
        is_active = i == active_idx
        x_slide = int((1.0 - st_t) * 60)
        y1 = start_y + i * (card_h + gap)
        y2 = y1 + card_h
        x1 = pad_x + x_slide
        x2 = w - pad_x + x_slide

        if is_active:
            fill = (250, 204, 21, int(28 * st_t))
            outline = (250, 204, 21, int(235 * st_t))
            num_bg = (250, 204, 21, int(245 * st_t))
            num_fg = (15, 23, 42, int(255 * st_t))
            txt_col = (254, 249, 195, int(255 * st_t))
        else:
            fill = (30, 41, 59, int(195 * st_t))
            outline = (148, 163, 184, int(90 * st_t))
            num_bg = (16, 185, 129, int(220 * st_t))
            num_fg = (255, 255, 255, int(255 * st_t))
            txt_col = (226, 232, 240, int(240 * st_t))

        draw_rounded_card(ov, (x1, y1, x2, y2), radius=16, fill=fill, outline=outline, width=3 if is_active else 2)

        # Step number badge
        badge_r = min(28, card_h // 3)
        cx = x1 + 48
        cy = (y1 + y2) // 2
        draw.ellipse((cx - badge_r, cy - badge_r, cx + badge_r, cy + badge_r), fill=num_bg)
        label_num = f"{i + 1}" if is_active else "✓"
        nb = draw.textbbox((0, 0), label_num, font=fonts["h3"])
        draw.text((cx - (nb[2] - nb[0]) // 2, cy - (nb[3] - nb[1]) // 2 - 4), label_num, font=fonts["h3"], fill=num_fg)

        # Step text (supports dict {"expr": ..., "note": ...} or plain str)
        if isinstance(step, dict):
            main_txt = str(step.get("expr") or step.get("text") or "")
            note_txt = str(step.get("note") or "")
        else:
            main_txt = str(step)
            note_txt = ""

        draw.text((x1 + 98, y1 + int(card_h * 0.22)), main_txt, font=fonts["formula"], fill=txt_col)
        if note_txt:
            draw.text((x1 + 98, y1 + int(card_h * 0.60)), note_txt, font=fonts["small"], fill=(148, 163, 184, int(235 * st_t)))

    # Bottom golden takeaway bar
    if takeaway:
        tk_t = ease_out_back((progress - 0.78) / 0.16)
        if tk_t > 0.01:
            bar_y2 = h - int(h * 0.065)
            bar_y1 = bar_y2 - int(h * 0.095)
            alpha = int(clamp(tk_t) * 255)
            draw_rounded_card(
                ov,
                (pad_x, bar_y1, w - pad_x, bar_y2),
                radius=16,
                fill=(16, 185, 129, int(36 * clamp(tk_t))),
                outline=(52, 211, 153, int(220 * clamp(tk_t))),
                width=2,
            )
            draw.text(
                (pad_x + 28, bar_y1 + int((bar_y2 - bar_y1) * 0.28)),
                f"★ 记忆口诀：{takeaway}",
                font=fonts["h3"],
                fill=(167, 243, 208, alpha),
            )

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_concept_diagram(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
    embedded_img: Image.Image | None = None,
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    title = str(payload.get("title") or "核心知识图谱")
    subtitle = str(payload.get("subtitle") or "结构化思维拆解")
    nodes = list(
        payload.get("nodes")
        or [
            {"title": "概念 A", "detail": "核心特征与生活比喻"},
            {"title": "概念 B", "detail": "对比差异与解题切入点"},
            {"title": "规律总结", "detail": "一招通用的判断方法"},
        ]
    )

    pad_x = int(w * 0.06)
    head_t = ease_out_cubic(progress / 0.16)
    draw.text((pad_x, int(h * 0.07)), title, font=fonts["h1"], fill=(248, 250, 252, int(255 * head_t)))
    draw.text((pad_x, int(h * 0.145)), subtitle, font=fonts["body"], fill=(125, 211, 252, int(235 * head_t)))

    # Optional embedded cartoon teacher / diagram PiP in top-right corner
    if embedded_img is not None:
        pip_size = int(min(w, h) * 0.18)
        pip_scale = 0.92 + 0.08 * ease_out_cubic(progress)
        sz = max(48, int(pip_size * pip_scale))
        thumb = ImageOps.fit(embedded_img, (sz, sz), method=Image.Resampling.LANCZOS)
        mask = Image.new("L", (sz, sz), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, sz - 1, sz - 1), fill=255)
        px = w - pad_x - sz
        py = int(h * 0.05)
        ov.paste(thumb, (px, py), mask)
        draw.ellipse((px - 3, py - 3, px + sz + 3, py + sz + 3), outline=(56, 189, 248, 220), width=4)

    # Render mind-map / comparison cards
    n = max(1, min(len(nodes), 4))
    vertical = h > w
    palette = [
        ((56, 189, 248), (14, 116, 144)),
        ((249, 115, 22), (154, 52, 18)),
        ((52, 211, 153), (6, 95, 70)),
        ((167, 139, 250), (91, 33, 182)),
    ]

    area_top = int(h * 0.25)
    area_bot = int(h * 0.86)
    for i, node in enumerate(nodes[:n]):
        nt = ease_out_back((progress - (0.12 + i * 0.16)) / 0.18)
        if nt <= 0.01:
            continue
        accent, dark = palette[i % len(palette)]
        if vertical:
            gap = int(h * 0.025)
            ch = (area_bot - area_top - gap * (n - 1)) // n
            x1, x2 = pad_x, w - pad_x
            y1 = area_top + i * (ch + gap)
            y2 = y1 + ch
        else:
            gap = int(w * 0.028)
            cw = (w - pad_x * 2 - gap * (n - 1)) // n
            x1 = pad_x + i * (cw + gap)
            x2 = x1 + cw
            y1, y2 = area_top, area_bot

        scale_off = int((1.0 - clamp(nt)) * 28)
        alpha = int(clamp(nt) * 255)
        draw_rounded_card(
            ov,
            (x1, y1 + scale_off, x2, y2 + scale_off),
            radius=20,
            fill=(15, 23, 42, int(215 * clamp(nt))),
            outline=(accent[0], accent[1], accent[2], int(210 * clamp(nt))),
            width=3,
        )
        # Top accent stripe
        draw.rounded_rectangle(
            (x1 + 20, y1 + scale_off + 20, x1 + 88, y1 + scale_off + 28),
            radius=4,
            fill=(accent[0], accent[1], accent[2], alpha),
        )
        n_title = str(node.get("title") if isinstance(node, dict) else node)
        n_detail = str(node.get("detail") if isinstance(node, dict) else "")
        draw.text((x1 + 22, y1 + scale_off + 46), n_title, font=fonts["h2"], fill=(248, 250, 252, alpha))

        detail_lines = wrap_text(draw, n_detail, fonts["body"], (x2 - x1) - 44)
        ty = y1 + scale_off + 116
        for line in detail_lines[:5]:
            draw.text((x1 + 22, ty), line, font=fonts["body"], fill=(203, 213, 225, int(alpha * 0.92)))
            ty += int(min(w, h) * 0.044)

        # Draw connector arrow to next node on horizontal layouts
        if not vertical and i < n - 1 and nt > 0.7:
            ay = (y1 + y2) // 2
            ax1 = x2 + 4
            ax2 = x2 + gap - 4
            draw.line([(ax1, ay), (ax2, ay)], fill=(148, 163, 184, 180), width=4)

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_quiz_recap(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    question = str(payload.get("question") or "随堂思考：你能用今天的方法秒算出答案吗？")
    answer = str(payload.get("answer") or "答案揭晓：先假设全抬脚，再除以脚数差！")
    recap = str(payload.get("recap") or "记住口诀：总脚减假设，差额除腿差！")

    pad_x = int(w * 0.08)
    # Question card
    qt = ease_out_cubic(progress / 0.15)
    q_box = (pad_x, int(h * 0.12), w - pad_x, int(h * 0.42))
    draw_rounded_card(
        ov,
        q_box,
        radius=22,
        fill=(30, 27, 75, int(215 * qt)),
        outline=(167, 139, 250, int(220 * qt)),
        width=3,
    )
    draw.text((pad_x + 34, int(h * 0.15)), "💡 互动小测 · 倒计时思考", font=fonts["small_bold"], fill=(196, 181, 253, int(255 * qt)))
    qlines = wrap_text(draw, question, fonts["h2"], (w - pad_x * 2) - 68)
    qy = int(h * 0.215)
    for line in qlines[:3]:
        draw.text((pad_x + 34, qy), line, font=fonts["h2"], fill=(255, 255, 255, int(255 * qt)))
        qy += int(min(w, h) * 0.058)

    # Countdown bar (fills during progress 0.15 -> 0.58)
    bar_y = int(h * 0.47)
    bar_h = 18
    draw.rounded_rectangle((pad_x, bar_y, w - pad_x, bar_y + bar_h), radius=9, fill=(255, 255, 255, 32))
    cd_p = clamp((progress - 0.12) / 0.46)
    fill_w = int((w - pad_x * 2) * cd_p)
    if fill_w > 6:
        bar_col = (249, 115, 22, 240) if cd_p < 1.0 else (16, 185, 129, 245)
        draw.rounded_rectangle((pad_x, bar_y, pad_x + fill_w, bar_y + bar_h), radius=9, fill=bar_col)

    # Answer reveal after progress >= 0.58
    if progress >= 0.56:
        at = ease_out_back((progress - 0.56) / 0.18)
        aa = int(clamp(at) * 255)
        a_box = (pad_x, int(h * 0.54), w - pad_x, int(h * 0.74))
        draw_rounded_card(
            ov,
            a_box,
            radius=20,
            fill=(6, 78, 59, int(205 * clamp(at))),
            outline=(52, 211, 153, int(235 * clamp(at))),
            width=3,
        )
        draw.text((pad_x + 34, int(h * 0.57)), "✓ 答案揭晓", font=fonts["small_bold"], fill=(110, 231, 183, aa))
        alines = wrap_text(draw, answer, fonts["h2"], (w - pad_x * 2) - 68)
        ay = int(h * 0.625)
        for line in alines[:2]:
            draw.text((pad_x + 34, ay), line, font=fonts["h2"], fill=(236, 253, 245, aa))
            ay += int(min(w, h) * 0.055)

    # Golden recap pill
    if progress >= 0.74:
        rt = ease_out_cubic((progress - 0.74) / 0.16)
        r_box = (pad_x, int(h * 0.79), w - pad_x, int(h * 0.90))
        draw_rounded_card(
            ov,
            r_box,
            radius=16,
            fill=(250, 204, 21, int(34 * rt)),
            outline=(250, 204, 21, int(225 * rt)),
            width=2,
        )
        draw.text((pad_x + 34, int(h * 0.822)), f"🏆 核心总结：{recap}", font=fonts["h3"], fill=(254, 240, 138, int(255 * rt)))

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_spec_callout(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
    product_img: Image.Image | None = None,
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    title = str(payload.get("title") or "核心卖点参数拆解")
    brand = str(payload.get("brand") or "旗舰严选 · 实拍锁定")
    specs = list(payload.get("specs") or ["食品级316L内胆", "24小时长效锁温", "轻量便携仅210g", "一键单手直饮"])

    vertical = h > w
    pad_x = int(w * 0.07)

    # Header
    ht = ease_out_cubic(progress / 0.14)
    draw.text((pad_x, int(h * 0.06)), brand, font=fonts["small_bold"], fill=(253, 186, 116, int(245 * ht)))
    draw.text((pad_x, int(h * 0.105)), title, font=fonts["h1"], fill=(255, 255, 255, int(255 * ht)))

    # Product showcase card (center-top on vertical, left half on horizontal)
    zoom = 1.0 + 0.07 * ease_in_out_quad(progress)
    if vertical:
        pbox = (int(w * 0.14), int(h * 0.18), int(w * 0.86), int(h * 0.50))
    else:
        pbox = (pad_x, int(h * 0.22), int(w * 0.48), int(h * 0.86))

    pw, ph = pbox[2] - pbox[0], pbox[3] - pbox[1]
    draw_rounded_card(ov, pbox, radius=24, fill=(255, 255, 255, 16), outline=(249, 115, 22, 160), width=3)

    if product_img is not None:
        inner_w, inner_h = int((pw - 24) * zoom), int((ph - 24) * zoom)
        fitted = ImageOps.contain(product_img, (inner_w, inner_h), method=Image.Resampling.LANCZOS)
        # Crop cleanly inside product box
        crop_box = Image.new("RGBA", (pw - 16, ph - 16), (0, 0, 0, 0))
        ox = (crop_box.width - fitted.width) // 2
        oy = (crop_box.height - fitted.height) // 2
        crop_box.paste(fitted, (ox, oy), fitted)
        ov.paste(crop_box, (pbox[0] + 8, pbox[1] + 8), crop_box)
    else:
        # Clean glowing vector spotlight emblem when no product image is provided
        cx, cy = (pbox[0] + pbox[2]) // 2, (pbox[1] + pbox[3]) // 2
        r = int(min(pw, ph) * 0.28 * zoom)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(249, 115, 22, 55), outline=(251, 146, 60, 220), width=4)
        draw.text((cx - 88, cy - 22), "PRODUCT", font=fonts["h2"], fill=(255, 255, 255, 235))

    # Diagonal light sweep across product box
    sweep_x = int(pbox[0] + (pw + 120) * progress - 60)
    draw.line([(sweep_x, pbox[1] + 10), (sweep_x - 45, pbox[3] - 10)], fill=(255, 255, 255, 45), width=18)

    # Elastic flying spec pills (respecting 9:16 Douyin safe zone on bottom 20%)
    n = min(4, max(1, len(specs)))
    if vertical:
        list_x1, list_x2 = pad_x, w - pad_x
        list_y1, list_y2 = int(h * 0.54), int(h * 0.80)
    else:
        list_x1, list_x2 = int(w * 0.53), w - pad_x
        list_y1, list_y2 = int(h * 0.24), int(h * 0.84)

    gap = 18
    pill_h = min(115, (list_y2 - list_y1 - gap * (n - 1)) // n)
    for i, sp in enumerate(specs[:n]):
        st = ease_out_back((progress - (0.14 + i * 0.14)) / 0.18)
        if st <= 0.01:
            continue
        x_off = int((1.0 - clamp(st)) * 90)
        py1 = list_y1 + i * (pill_h + gap)
        py2 = py1 + pill_h
        alpha = int(clamp(st) * 255)
        draw_rounded_card(
            ov,
            (list_x1 + x_off, py1, list_x2 + x_off, py2),
            radius=18,
            fill=(15, 23, 42, int(225 * clamp(st))),
            outline=(251, 146, 60, int(200 * clamp(st))),
            width=2,
        )
        draw.text((list_x1 + x_off + 28, py1 + int(pill_h * 0.28)), f"✦  {sp}", font=fonts["h3"], fill=(248, 250, 252, alpha))

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_price_cta(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    headline = str(payload.get("headline") or "限时福利 · 立即抢购")
    original_price = str(payload.get("original_price") or "¥299")
    deal_price = str(payload.get("deal_price") or "¥99")
    perks = list(payload.get("perks") or ["顺丰包邮", "30天无忧退换", "限时赠替换装"])
    cta_text = str(payload.get("cta_text") or "点击左下角小黄车立即锁单 →")

    pad_x = int(w * 0.08)
    cx = w // 2

    # Headline
    ht = ease_out_cubic(progress / 0.14)
    hb = draw.textbbox((0, 0), headline, font=fonts["h1"])
    draw.text((cx - (hb[2] - hb[0]) // 2, int(h * 0.14)), headline, font=fonts["h1"], fill=(254, 240, 138, int(255 * ht)))

    # Main price card (kept well above 9:16 Douyin bottom caption area)
    card_top = int(h * 0.25)
    card_bot = int(h * 0.62)
    ct = ease_out_back((progress - 0.08) / 0.18)
    draw_rounded_card(
        ov,
        (pad_x, card_top, w - pad_x, card_bot),
        radius=28,
        fill=(24, 18, 36, int(230 * clamp(ct))),
        outline=(249, 115, 22, int(230 * clamp(ct))),
        width=4,
    )

    # Original price + animated red strikethrough
    orig_label = f"日常价 {original_price}"
    ob = draw.textbbox((0, 0), orig_label, font=fonts["h2"])
    ox = cx - (ob[2] - ob[0]) // 2
    oy = card_top + int((card_bot - card_top) * 0.14)
    draw.text((ox, oy), orig_label, font=fonts["h2"], fill=(161, 161, 170, int(240 * clamp(ct))))
    strike_p = ease_out_cubic((progress - 0.25) / 0.16)
    if strike_p > 0.01:
        sx1 = ox - 10
        sx2 = int(sx1 + ((ob[2] - ob[0]) + 20) * strike_p)
        sy = oy + (ob[3] - ob[1]) // 2 + 4
        draw.line([(sx1, sy), (sx2, sy)], fill=(239, 68, 68, 250), width=6)

    # Deal price giant punch-in
    dt = ease_out_back((progress - 0.34) / 0.20)
    if dt > 0.01:
        deal_label = f"到手价  {deal_price}"
        db = draw.textbbox((0, 0), deal_label, font=fonts["giant"])
        dx = cx - (db[2] - db[0]) // 2
        dy = card_top + int((card_bot - card_top) * 0.44)
        draw.text((dx, dy), deal_label, font=fonts["giant"], fill=(251, 146, 60, int(255 * clamp(dt))))

    # Perks badges
    pt = ease_out_cubic((progress - 0.50) / 0.18)
    if pt > 0.01 and perks:
        perk_line = "   ·   ".join(str(p) for p in perks[:4])
        pb = draw.textbbox((0, 0), perk_line, font=fonts["h3"])
        draw.text((cx - (pb[2] - pb[0]) // 2, int(h * 0.655)), perk_line, font=fonts["h3"], fill=(167, 243, 208, int(245 * pt)))

    # Pulsing CTA button bar (safe above 22% bottom margin for 9:16)
    cta_t = ease_out_back((progress - 0.58) / 0.18)
    if cta_t > 0.01:
        pulse = 1.0 + 0.025 * math.sin(progress * math.pi * 8.0)
        bw = int((w - pad_x * 2) * 0.86 * pulse)
        bh = int(min(w, h) * 0.095)
        bx1 = cx - bw // 2
        by1 = int(h * 0.72)
        draw_rounded_card(
            ov,
            (bx1, by1, bx1 + bw, by1 + bh),
            radius=bh // 2,
            fill=(234, 88, 12, int(245 * clamp(cta_t))),
            outline=(253, 186, 116, int(240 * clamp(cta_t))),
            width=3,
        )
        cb = draw.textbbox((0, 0), cta_text, font=fonts["h3"])
        draw.text(
            (cx - (cb[2] - cb[0]) // 2, by1 + (bh - (cb[3] - cb[1])) // 2 - 4),
            cta_text,
            font=fonts["h3"],
            fill=(255, 255, 255, int(255 * clamp(cta_t))),
        )

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_cinematic_title(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
) -> Image.Image:
    w, h = bg.size
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    chapter_label = str(payload.get("chapter_label") or "ACT I  ·  THE AWAKENING")
    title = str(payload.get("title") or "苍穹坠落之夜")
    subtitle = str(payload.get("subtitle") or "深渊领主 · 莫德凯撒 登场")
    dialogue = str(payload.get("dialogue") or "")

    # Fade in 0..0.22, hold, fade out 0.84..1.0
    if progress < 0.22:
        vis = ease_out_cubic(progress / 0.22)
    elif progress > 0.84:
        vis = 1.0 - ease_in_out_quad((progress - 0.84) / 0.16)
    else:
        vis = 1.0

    # Drifting ember / gold particles (deterministic pseudo-random)
    for i in range(28):
        seed_x = ((i * 197 + 43) % 1000) / 1000.0
        seed_y = ((i * 313 + 71) % 1000) / 1000.0
        px = int(((seed_x + progress * 0.08 * (1 if i % 2 == 0 else -1)) % 1.0) * w)
        py = int(((seed_y - progress * (0.12 + (i % 5) * 0.03)) % 1.0) * h)
        r = 2 + (i % 4)
        pa = int((70 + (i % 4) * 35) * vis)
        col = (251, 191, 36, pa) if i % 3 != 0 else (249, 115, 22, pa)
        draw.ellipse((px - r, py - r, px + r, py + r), fill=col)

    # Cinema widescreen black letterbox bars
    bar_h = int(h * 0.115)
    draw.rectangle((0, 0, w, bar_h), fill=(0, 0, 0, 255))
    draw.rectangle((0, h - bar_h, w, h), fill=(0, 0, 0, 255))

    cx, cy = w // 2, h // 2
    alpha = int(clamp(vis) * 255)

    # Chapter label
    cl_b = draw.textbbox((0, 0), chapter_label, font=fonts["small_bold"])
    draw.text((cx - (cl_b[2] - cl_b[0]) // 2, cy - int(h * 0.13)), chapter_label, font=fonts["small_bold"], fill=(251, 191, 36, int(alpha * 0.9)))

    # Expanding gold rule
    rule_w = int(w * 0.36 * ease_out_cubic(min(1.0, progress / 0.30)))
    draw.rectangle((cx - rule_w // 2, cy - int(h * 0.075), cx + rule_w // 2, cy - int(h * 0.075) + 3), fill=(245, 158, 11, int(alpha * 0.85)))

    # Main gold-white title
    tb = draw.textbbox((0, 0), title, font=fonts["giant"])
    draw.text((cx - (tb[2] - tb[0]) // 2, cy - int(h * 0.055)), title, font=fonts["giant"], fill=(254, 243, 199, alpha))

    # Subtitle
    sb = draw.textbbox((0, 0), subtitle, font=fonts["h3"])
    draw.text((cx - (sb[2] - sb[0]) // 2, cy + int(h * 0.08)), subtitle, font=fonts["h3"], fill=(203, 213, 225, int(alpha * 0.9)))

    # Optional RPG cutscene dialogue inside bottom black bar
    if dialogue:
        db = draw.textbbox((0, 0), dialogue, font=fonts["body"])
        draw.text((cx - (db[2] - db[0]) // 2, h - bar_h + (bar_h - (db[3] - db[1])) // 2 - 4), dialogue, font=fonts["body"], fill=(241, 245, 249, alpha))

    return Image.alpha_composite(frame, ov).convert("RGB")


def render_motion_card(
    *,
    template: str,
    payload: dict[str, Any],
    output_path: Path,
    duration: float = 4.0,
    aspect_ratio: str = "16:9",
    resolution: str = "1080p",
    fps: int = 60,
) -> dict[str, Any]:
    """Render one of the 6 pure-code motion graphics templates directly to 60fps MP4."""
    tpl = template if template in SUPPORTED_TEMPLATES else "formula_steps"
    width, height = resolve_dimensions(aspect_ratio, resolution)
    dur = max(1.0, float(duration))
    target_fps = max(24, int(fps))
    total_frames = max(1, int(round(dur * target_fps)))

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_ffmpeg_bin("ffmpeg")

    base_scale = min(width, height)
    fonts = {
        "giant": load_font(int(base_scale * 0.088), bold=True),
        "h1": load_font(int(base_scale * 0.055), bold=True),
        "h2": load_font(int(base_scale * 0.040), bold=True),
        "h3": load_font(int(base_scale * 0.032), bold=True),
        "formula": load_font(int(base_scale * 0.036), bold=True),
        "body": load_font(int(base_scale * 0.028), bold=False),
        "small_bold": load_font(int(base_scale * 0.023), bold=True),
        "small": load_font(int(base_scale * 0.022), bold=False),
    }

    bg = _build_background(tpl, width, height)
    embedded_img = _load_optional_image(payload.get("image_path") or payload.get("avatar_path"))

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(target_fps),
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t",
        f"{dur:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(dest),
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        for idx in range(total_frames):
            progress = idx / float(max(1, total_frames - 1))
            if tpl == "formula_steps":
                img = _render_frame_formula_steps(bg, progress, payload, fonts)
            elif tpl == "concept_diagram":
                img = _render_frame_concept_diagram(bg, progress, payload, fonts, embedded_img)
            elif tpl == "quiz_recap":
                img = _render_frame_quiz_recap(bg, progress, payload, fonts)
            elif tpl == "spec_callout":
                img = _render_frame_spec_callout(bg, progress, payload, fonts, embedded_img)
            elif tpl == "price_cta":
                img = _render_frame_price_cta(bg, progress, payload, fonts)
            else:
                img = _render_frame_cinematic_title(bg, progress, payload, fonts)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    stderr_bytes = proc.stderr.read() if proc.stderr else b""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg motion render failed (exit {rc}): {stderr_bytes.decode('utf-8', errors='replace')[-600:]}")

    return {
        "template": tpl,
        "output_path": str(dest),
        "width": width,
        "height": height,
        "fps": target_fps,
        "duration": round(dur, 3),
        "frames": total_frames,
        "cost": 0.0,
    }
