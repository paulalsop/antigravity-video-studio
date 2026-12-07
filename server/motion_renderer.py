"""Pure-code 60fps vector-crisp motion graphics & $0 animatic renderer (Pillow + FFmpeg pipe).

Zero API cost, 100% accurate CJK typography & formulas across 7 commercial templates:
  - Education:   formula_steps, concept_diagram, quiz_recap
  - E-commerce:  spec_callout, price_cta
  - Game CG:     cinematic_title
  - Pre-vis:     animatic_card ($0 dynamic storyboard preview with optional Ken Burns anchor)
"""

from __future__ import annotations

import functools
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from errors import make_sibling_tmp_path

# Cross-platform priority list of crisp CJK fonts on macOS, Linux & Windows.
CJK_FONT_CANDIDATES: list[tuple[str, str]] = [
    ("/System/Library/Fonts/PingFang.ttc", "PingFang SC"),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", "Hiragino Sans GB"),
    ("/System/Library/Fonts/STHeiti Medium.ttc", "Heiti SC"),
    ("/System/Library/Fonts/STHeiti Light.ttc", "Heiti SC"),
    ("/System/Library/Fonts/Supplemental/Songti.ttc", "Songti SC"),
    ("/Library/Fonts/Arial Unicode.ttf", "Arial Unicode MS"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "Noto Sans CJK SC"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "Noto Sans CJK SC"),
    ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "WenQuanYi Micro Hei"),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "WenQuanYi Zen Hei"),
    ("C:/Windows/Fonts/msyh.ttc", "Microsoft YaHei"),
    ("C:/Windows/Fonts/simhei.ttf", "SimHei"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVu Sans"),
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
    ("21:9", "480p"): (1120, 480),
    ("1:1", "1080p"): (1080, 1080),
    ("1:1", "720p"): (720, 720),
    ("1:1", "480p"): (480, 480),
}

SUPPORTED_TEMPLATES = (
    "formula_steps",
    "concept_diagram",
    "quiz_recap",
    "spec_callout",
    "price_cta",
    "cinematic_title",
    "animatic_card",
)

# Tokenize into ASCII words/numbers, whitespace, or individual CJK/symbol chars for clean mixed wrapping.
_WRAP_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+(?:['’.\-:/][A-Za-z0-9_]+)*|\s+|.")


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


@functools.lru_cache(maxsize=1)
def detect_cjk_font_info() -> dict[str, Any]:
    """Probe the best available CJK font cross-platform (candidates -> fc-match -> fallback)."""
    env_font = os.environ.get("AVT_CJK_FONT")
    if env_font and Path(env_font).exists():
        return {"path": env_font, "family": Path(env_font).stem, "cjk_ready": True}

    for path, family in CJK_FONT_CANDIDATES:
        if Path(path).exists():
            return {
                "path": path,
                "family": family,
                "cjk_ready": family != "DejaVu Sans",
            }

    # Linux fontconfig fallback
    fc_match = shutil.which("fc-match")
    if fc_match:
        try:
            proc = subprocess.run(
                [fc_match, "-f", "%{file}\n%{family}", ":lang=zh"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
            if len(lines) >= 2 and Path(lines[0]).exists():
                return {"path": lines[0], "family": lines[1].split(",")[0], "cjk_ready": True}
        except Exception:
            pass

    return {"path": None, "family": "Sans", "cjk_ready": False}


def find_cjk_font_path() -> str | None:
    return detect_cjk_font_info()["path"]


def detect_cjk_font_family() -> str:
    return str(detect_cjk_font_info()["family"])


@functools.lru_cache(maxsize=96)
def _load_font_cached(font_path: str | None, size: int, bold: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path:
        indices = (2, 1, 0) if (bold and font_path.endswith(".ttc")) else (0,)
        for idx in indices:
            try:
                return ImageFont.truetype(font_path, size=max(10, int(size)), index=idx)
            except Exception:
                continue
    return ImageFont.load_default()


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return _load_font_cached(find_cjk_font_path(), max(10, int(size)), bool(bold))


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
    """Fast vertical gradient rendered via 1px column buffer stretched to full width."""
    denom = max(1, height - 1)
    r0, g0, b0 = top_rgb
    dr, dg, db = bottom_rgb[0] - r0, bottom_rgb[1] - g0, bottom_rgb[2] - b0
    buf = bytearray(height * 3)
    for y in range(height):
        t = y / denom
        off = y * 3
        buf[off] = int(r0 + dr * t)
        buf[off + 1] = int(g0 + dg * t)
        buf[off + 2] = int(b0 + db * t)
    strip = Image.frombytes("RGB", (1, height), bytes(buf))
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


_MEASURE_DRAW = ImageDraw.Draw(Image.new("RGBA", (4, 4)))


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any) -> int:
    if not text:
        return 0
    bbox = draw.textbbox((0, 0), text, font=font)
    return max(0, bbox[2] - bbox[0])


@functools.lru_cache(maxsize=2048)
def _wrap_text_cached(
    font_key: tuple[Any, ...],
    text: str,
    limit: int,
    font: Any,
) -> tuple[str, ...]:
    draw = _MEASURE_DRAW
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        tokens = _WRAP_TOKEN_RE.findall(paragraph)
        current = ""
        for tok in tokens:
            if not current and tok.isspace():
                continue
            trial = current + tok
            if _text_width(draw, trial, font) <= limit:
                current = trial
                continue
            if current:
                lines.append(current.rstrip())
                current = ""
            if tok.isspace():
                continue
            if _text_width(draw, tok, font) <= limit:
                current = tok
            else:
                chunk = ""
                for ch in tok:
                    if _text_width(draw, chunk + ch, font) <= limit or not chunk:
                        chunk += ch
                    else:
                        lines.append(chunk)
                        chunk = ch
                current = chunk
        if current:
            lines.append(current.rstrip())
    return tuple(lines) if lines else ("",)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    """Mixed CJK/English word-aware wrapping that never splits ASCII words unless wider than max_width."""
    limit = max(40, int(max_width))
    raw = str(text or "")
    fkey = (getattr(font, "path", None), getattr(font, "size", 0), getattr(font, "index", 0), id(font))
    return list(_wrap_text_cached(fkey, raw, limit, font))


@functools.lru_cache(maxsize=2048)
def _fit_single_line_cached(
    font_path: str | None,
    txt: str,
    base_size: int,
    max_width: int,
    bold: bool,
    min_size: int,
) -> tuple[str, Any]:
    draw = _MEASURE_DRAW
    size = max(min_size, int(base_size))
    font = _load_font_cached(font_path, size, bold)
    while size > min_size and _text_width(draw, txt, font) > max_width:
        size = max(min_size, int(size * 0.88))
        font = _load_font_cached(font_path, size, bold)
    if _text_width(draw, txt, font) > max_width and len(txt) > 3:
        lo, hi = 2, len(txt)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _text_width(draw, txt[:mid] + "…", font) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        txt = txt[:lo] + "…"
    return txt, font


def fit_single_line(
    draw: ImageDraw.ImageDraw,
    text: str,
    base_size: int,
    max_width: int,
    *,
    bold: bool = True,
    min_size: int = 16,
) -> tuple[str, Any]:
    """Shrink font size gracefully to prevent clipping; ellipsize only if still too wide at min_size."""
    txt = str(text or "").strip()
    return _fit_single_line_cached(find_cjk_font_path(), txt, int(base_size), int(max_width), bool(bold), int(min_size))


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
        with Image.open(p) as raw:
            return ImageOps.exif_transpose(raw).convert("RGBA")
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
    if template == "animatic_card":
        bg = make_vertical_gradient(width, height, (12, 15, 24), (20, 25, 39))
        bg = add_subtle_grid(bg, spacing=max(48, width // 22), color=(148, 163, 184, 16))
        bg = draw_glow_orb(bg, (int(width * 0.82), int(height * 0.22)), int(min(width, height) * 0.28), (249, 115, 22), 36)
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
    base_scale = min(w, h)
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    badge = str(payload.get("badge") or "核心公式分步推导")
    title = str(payload.get("title") or "数学推导板书")
    steps = list(payload.get("steps") or ["步骤 1：列出已知条件", "步骤 2：逐步消元计算", "步骤 3：得出最终结论"])
    takeaway = str(payload.get("takeaway") or "")

    pad_x = int(w * 0.065)
    top_y = int(h * 0.075)
    usable_w = w - pad_x * 2

    head_t = ease_out_cubic(progress / 0.14)
    head_y_off = int((1.0 - head_t) * 24)
    a_head = int(255 * head_t)
    badge_w = min(usable_w, max(int(w * 0.22), _text_width(draw, badge, fonts["small_bold"]) + 38))
    draw_rounded_card(
        ov,
        (pad_x, top_y + head_y_off, pad_x + badge_w, top_y + head_y_off + int(h * 0.045)),
        radius=12,
        fill=(249, 115, 22, int(48 * head_t)),
        outline=(251, 146, 60, int(190 * head_t)),
        width=2,
    )
    draw.text((pad_x + 18, top_y + head_y_off + int(h * 0.01)), badge, font=fonts["small_bold"], fill=(253, 186, 116, a_head))

    title_fit, title_font = fit_single_line(draw, title, int(base_scale * 0.055), usable_w, bold=True)
    draw.text((pad_x, top_y + head_y_off + int(h * 0.06)), title_fit, font=title_font, fill=(248, 250, 252, a_head))

    line_y = top_y + int(h * 0.145)
    line_w = int(usable_w * ease_out_cubic(progress / 0.18))
    draw.rectangle((pad_x, line_y, pad_x + line_w, line_y + 3), fill=(56, 189, 248, 190))

    n = max(1, len(steps))
    avail_h = int(h * (0.62 if takeaway else 0.72))
    gap = int(h * 0.022)
    card_h = min(int(h * 0.155), max(64, (avail_h - gap * (n - 1)) // n))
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

        badge_r = min(28, card_h // 3)
        cx = x1 + 48
        cy = (y1 + y2) // 2
        draw.ellipse((cx - badge_r, cy - badge_r, cx + badge_r, cy + badge_r), fill=num_bg)
        label_num = f"{i + 1}" if is_active else "✓"
        nb = draw.textbbox((0, 0), label_num, font=fonts["h3"])
        draw.text((cx - (nb[2] - nb[0]) // 2, cy - (nb[3] - nb[1]) // 2 - 4), label_num, font=fonts["h3"], fill=num_fg)

        if isinstance(step, dict):
            main_txt = str(step.get("expr") or step.get("text") or "")
            note_txt = str(step.get("note") or "")
        else:
            main_txt = str(step)
            note_txt = ""

        step_max_w = max(120, (x2 - x1) - 122)
        fit_main, main_font = fit_single_line(draw, main_txt, int(base_scale * 0.036), step_max_w, bold=True)
        draw.text((x1 + 98, y1 + int(card_h * (0.20 if note_txt else 0.30))), fit_main, font=main_font, fill=txt_col)
        if note_txt:
            fit_note, note_font = fit_single_line(draw, note_txt, int(base_scale * 0.022), step_max_w, bold=False, min_size=14)
            draw.text((x1 + 98, y1 + int(card_h * 0.60)), fit_note, font=note_font, fill=(148, 163, 184, int(235 * st_t)))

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
            tk_fit, tk_font = fit_single_line(draw, f"★ 记忆口诀：{takeaway}", int(base_scale * 0.032), usable_w - 56, bold=True)
            draw.text(
                (pad_x + 28, bar_y1 + int((bar_y2 - bar_y1) * 0.28)),
                tk_fit,
                font=tk_font,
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
    base_scale = min(w, h)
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
    usable_w = w - pad_x * 2 - (int(min(w, h) * 0.20) if embedded_img is not None else 0)
    head_t = ease_out_cubic(progress / 0.16)
    t_fit, t_font = fit_single_line(draw, title, int(base_scale * 0.055), usable_w, bold=True)
    s_fit, s_font = fit_single_line(draw, subtitle, int(base_scale * 0.028), usable_w, bold=False)
    draw.text((pad_x, int(h * 0.07)), t_fit, font=t_font, fill=(248, 250, 252, int(255 * head_t)))
    draw.text((pad_x, int(h * 0.145)), s_fit, font=s_font, fill=(125, 211, 252, int(235 * head_t)))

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
        accent, _ = palette[i % len(palette)]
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
        draw.rounded_rectangle(
            (x1 + 20, y1 + scale_off + 20, x1 + 88, y1 + scale_off + 28),
            radius=4,
            fill=(accent[0], accent[1], accent[2], alpha),
        )
        n_title = str(node.get("title") if isinstance(node, dict) else node)
        n_detail = str(node.get("detail") if isinstance(node, dict) else "")
        nt_fit, nt_font = fit_single_line(draw, n_title, int(base_scale * 0.040), (x2 - x1) - 44, bold=True)
        draw.text((x1 + 22, y1 + scale_off + 46), nt_fit, font=nt_font, fill=(248, 250, 252, alpha))

        detail_lines = wrap_text(draw, n_detail, fonts["body"], (x2 - x1) - 44)
        ty = y1 + scale_off + 116
        for line in detail_lines[:5]:
            draw.text((x1 + 22, ty), line, font=fonts["body"], fill=(203, 213, 225, int(alpha * 0.92)))
            ty += int(min(w, h) * 0.044)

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
    base_scale = min(w, h)
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    question = str(payload.get("question") or "随堂思考：你能用今天的方法秒算出答案吗？")
    answer = str(payload.get("answer") or "答案揭晓：先假设全抬脚，再除以脚数差！")
    recap = str(payload.get("recap") or "记住口诀：总脚减假设，差额除腿差！")

    pad_x = int(w * 0.08)
    inner_w = (w - pad_x * 2) - 68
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
    draw.text((pad_x + 34, int(h * 0.15)), "互动小测 · 倒计时思考", font=fonts["small_bold"], fill=(196, 181, 253, int(255 * qt)))
    qlines = wrap_text(draw, question, fonts["h2"], inner_w)
    qy = int(h * 0.215)
    for line in qlines[:3]:
        draw.text((pad_x + 34, qy), line, font=fonts["h2"], fill=(255, 255, 255, int(255 * qt)))
        qy += int(min(w, h) * 0.058)

    bar_y = int(h * 0.47)
    bar_h = 18
    draw.rounded_rectangle((pad_x, bar_y, w - pad_x, bar_y + bar_h), radius=9, fill=(255, 255, 255, 32))
    cd_p = clamp((progress - 0.12) / 0.46)
    fill_w = int((w - pad_x * 2) * cd_p)
    if fill_w > 6:
        bar_col = (249, 115, 22, 240) if cd_p < 1.0 else (16, 185, 129, 245)
        draw.rounded_rectangle((pad_x, bar_y, pad_x + fill_w, bar_y + bar_h), radius=9, fill=bar_col)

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
        alines = wrap_text(draw, answer, fonts["h2"], inner_w)
        ay = int(h * 0.625)
        for line in alines[:2]:
            draw.text((pad_x + 34, ay), line, font=fonts["h2"], fill=(236, 253, 245, aa))
            ay += int(min(w, h) * 0.055)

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
        rc_fit, rc_font = fit_single_line(draw, f"★ 核心总结：{recap}", int(base_scale * 0.032), inner_w, bold=True)
        draw.text((pad_x + 34, int(h * 0.822)), rc_fit, font=rc_font, fill=(254, 240, 138, int(255 * rt)))

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_spec_callout(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
    product_img: Image.Image | None = None,
) -> Image.Image:
    w, h = bg.size
    base_scale = min(w, h)
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    title = str(payload.get("title") or "核心卖点参数拆解")
    brand = str(payload.get("brand") or "旗舰严选 · 实拍锁定")
    specs = list(payload.get("specs") or ["食品级316L内胆", "24小时长效锁温", "轻量便携仅210g", "一键单手直饮"])

    vertical = h > w
    pad_x = int(w * 0.07)
    usable_w = w - pad_x * 2

    ht = ease_out_cubic(progress / 0.14)
    b_fit, b_font = fit_single_line(draw, brand, int(base_scale * 0.023), usable_w, bold=True)
    t_fit, t_font = fit_single_line(draw, title, int(base_scale * 0.055), usable_w, bold=True)
    draw.text((pad_x, int(h * 0.06)), b_fit, font=b_font, fill=(253, 186, 116, int(245 * ht)))
    draw.text((pad_x, int(h * 0.105)), t_fit, font=t_font, fill=(255, 255, 255, int(255 * ht)))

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
        crop_box = Image.new("RGBA", (pw - 16, ph - 16), (0, 0, 0, 0))
        ox = (crop_box.width - fitted.width) // 2
        oy = (crop_box.height - fitted.height) // 2
        crop_box.paste(fitted, (ox, oy), fitted)
        ov.paste(crop_box, (pbox[0] + 8, pbox[1] + 8), crop_box)
    else:
        cx, cy = (pbox[0] + pbox[2]) // 2, (pbox[1] + pbox[3]) // 2
        r = int(min(pw, ph) * 0.28 * zoom)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(249, 115, 22, 55), outline=(251, 146, 60, 220), width=4)
        pb = draw.textbbox((0, 0), "PRODUCT", font=fonts["h2"])
        draw.text((cx - (pb[2] - pb[0]) // 2, cy - (pb[3] - pb[1]) // 2), "PRODUCT", font=fonts["h2"], fill=(255, 255, 255, 235))

    sweep_x = int(pbox[0] + (pw + 120) * progress - 60)
    draw.line([(sweep_x, pbox[1] + 10), (sweep_x - 45, pbox[3] - 10)], fill=(255, 255, 255, 45), width=18)

    n = min(4, max(1, len(specs)))
    if vertical:
        list_x1, list_x2 = pad_x, w - pad_x
        list_y1, list_y2 = int(h * 0.54), int(h * 0.77)  # Well above 22% bottom safe zone
    else:
        list_x1, list_x2 = int(w * 0.53), w - pad_x
        list_y1, list_y2 = int(h * 0.24), int(h * 0.84)

    gap = 18
    pill_h = min(115, max(54, (list_y2 - list_y1 - gap * (n - 1)) // n))
    pill_max_w = max(120, (list_x2 - list_x1) - 56)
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
        sp_fit, sp_font = fit_single_line(draw, f"✦  {sp}", int(base_scale * 0.032), pill_max_w, bold=True)
        draw.text((list_x1 + x_off + 28, py1 + int(pill_h * 0.28)), sp_fit, font=sp_font, fill=(248, 250, 252, alpha))

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_price_cta(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
) -> Image.Image:
    w, h = bg.size
    base_scale = min(w, h)
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    headline = str(payload.get("headline") or "限时福利 · 立即抢购")
    original_price = str(payload.get("original_price") or "¥299")
    deal_price = str(payload.get("deal_price") or "¥99")
    perks = list(payload.get("perks") or ["顺丰包邮", "30天无忧退换", "限时赠替换装"])
    cta_text = str(payload.get("cta_text") or "点击左下角小黄车立即锁单 →")

    pad_x = int(w * 0.08)
    usable_w = w - pad_x * 2
    cx = w // 2

    ht = ease_out_cubic(progress / 0.14)
    hl_fit, hl_font = fit_single_line(draw, headline, int(base_scale * 0.055), usable_w, bold=True)
    hb = draw.textbbox((0, 0), hl_fit, font=hl_font)
    draw.text((cx - (hb[2] - hb[0]) // 2, int(h * 0.14)), hl_fit, font=hl_font, fill=(254, 240, 138, int(255 * ht)))

    card_top = int(h * 0.24)
    card_bot = int(h * 0.58)
    ct = ease_out_back((progress - 0.08) / 0.18)
    draw_rounded_card(
        ov,
        (pad_x, card_top, w - pad_x, card_bot),
        radius=28,
        fill=(24, 18, 36, int(230 * clamp(ct))),
        outline=(249, 115, 22, int(230 * clamp(ct))),
        width=4,
    )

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

    dt = ease_out_back((progress - 0.34) / 0.20)
    if dt > 0.01:
        deal_fit, deal_font = fit_single_line(draw, f"到手价  {deal_price}", int(base_scale * 0.088), usable_w - 48, bold=True)
        db = draw.textbbox((0, 0), deal_fit, font=deal_font)
        dx = cx - (db[2] - db[0]) // 2
        dy = card_top + int((card_bot - card_top) * 0.44)
        draw.text((dx, dy), deal_fit, font=deal_font, fill=(251, 146, 60, int(255 * clamp(dt))))

    pt = ease_out_cubic((progress - 0.50) / 0.18)
    if pt > 0.01 and perks:
        perk_line = "   ·   ".join(str(p) for p in perks[:4])
        pk_fit, pk_font = fit_single_line(draw, perk_line, int(base_scale * 0.030), usable_w, bold=True)
        pb = draw.textbbox((0, 0), pk_fit, font=pk_font)
        draw.text((cx - (pb[2] - pb[0]) // 2, int(h * 0.615)), pk_fit, font=pk_font, fill=(167, 243, 208, int(245 * pt)))

    cta_t = ease_out_back((progress - 0.58) / 0.18)
    if cta_t > 0.01:
        pulse = 1.0 + 0.025 * math.sin(progress * math.pi * 8.0)
        bw = int(usable_w * 0.88 * pulse)
        bh = int(min(w, h) * 0.092)
        bx1 = cx - bw // 2
        by1 = int(h * 0.675)  # Safe above 22% bottom margin even on 9:16
        draw_rounded_card(
            ov,
            (bx1, by1, bx1 + bw, by1 + bh),
            radius=bh // 2,
            fill=(234, 88, 12, int(245 * clamp(cta_t))),
            outline=(253, 186, 116, int(240 * clamp(cta_t))),
            width=3,
        )
        cta_fit, cta_font = fit_single_line(draw, cta_text, int(base_scale * 0.032), bw - 44, bold=True)
        cb = draw.textbbox((0, 0), cta_fit, font=cta_font)
        draw.text(
            (cx - (cb[2] - cb[0]) // 2, by1 + (bh - (cb[3] - cb[1])) // 2 - 4),
            cta_fit,
            font=cta_font,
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
    base_scale = min(w, h)
    frame = bg.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    chapter_label = str(payload.get("chapter_label") or "ACT I  ·  THE AWAKENING")
    title = str(payload.get("title") or "苍穹坠落之夜")
    subtitle = str(payload.get("subtitle") or "深渊领主 · 莫德凯撒 登场")
    dialogue = str(payload.get("dialogue") or "")

    if progress < 0.22:
        vis = ease_out_cubic(progress / 0.22)
    elif progress > 0.84:
        vis = 1.0 - ease_in_out_quad((progress - 0.84) / 0.16)
    else:
        vis = 1.0

    for i in range(28):
        seed_x = ((i * 197 + 43) % 1000) / 1000.0
        seed_y = ((i * 313 + 71) % 1000) / 1000.0
        px = int(((seed_x + progress * 0.08 * (1 if i % 2 == 0 else -1)) % 1.0) * w)
        py = int(((seed_y - progress * (0.12 + (i % 5) * 0.03)) % 1.0) * h)
        r = 2 + (i % 4)
        pa = int((70 + (i % 4) * 35) * vis)
        col = (251, 191, 36, pa) if i % 3 != 0 else (249, 115, 22, pa)
        draw.ellipse((px - r, py - r, px + r, py + r), fill=col)

    bar_h = int(h * 0.115)
    draw.rectangle((0, 0, w, bar_h), fill=(0, 0, 0, 255))
    draw.rectangle((0, h - bar_h, w, h), fill=(0, 0, 0, 255))

    cx, cy = w // 2, h // 2
    alpha = int(clamp(vis) * 255)
    usable_w = int(w * 0.86)

    cl_fit, cl_font = fit_single_line(draw, chapter_label, int(base_scale * 0.023), usable_w, bold=True)
    cl_b = draw.textbbox((0, 0), cl_fit, font=cl_font)
    draw.text((cx - (cl_b[2] - cl_b[0]) // 2, cy - int(h * 0.13)), cl_fit, font=cl_font, fill=(251, 191, 36, int(alpha * 0.9)))

    rule_w = int(w * 0.36 * ease_out_cubic(min(1.0, progress / 0.30)))
    draw.rectangle((cx - rule_w // 2, cy - int(h * 0.075), cx + rule_w // 2, cy - int(h * 0.075) + 3), fill=(245, 158, 11, int(alpha * 0.85)))

    t_fit, t_font = fit_single_line(draw, title, int(base_scale * 0.088), usable_w, bold=True)
    tb = draw.textbbox((0, 0), t_fit, font=t_font)
    draw.text((cx - (tb[2] - tb[0]) // 2, cy - int(h * 0.055)), t_fit, font=t_font, fill=(254, 243, 199, alpha))

    s_fit, s_font = fit_single_line(draw, subtitle, int(base_scale * 0.032), usable_w, bold=True)
    sb = draw.textbbox((0, 0), s_fit, font=s_font)
    draw.text((cx - (sb[2] - sb[0]) // 2, cy + int(h * 0.08)), s_fit, font=s_font, fill=(203, 213, 225, int(alpha * 0.9)))

    if dialogue:
        d_fit, d_font = fit_single_line(draw, dialogue, int(base_scale * 0.028), usable_w, bold=False)
        db = draw.textbbox((0, 0), d_fit, font=d_font)
        draw.text((cx - (db[2] - db[0]) // 2, h - bar_h + (bar_h - (db[3] - db[1])) // 2 - 4), d_fit, font=d_font, fill=(241, 245, 249, alpha))

    return Image.alpha_composite(frame, ov).convert("RGB")


def _render_frame_animatic_card(
    bg: Image.Image,
    progress: float,
    payload: dict[str, Any],
    fonts: dict[str, Any],
    anchor_img: Image.Image | None = None,
) -> Image.Image:
    """Zero-cost dynamic storyboard pre-visualization card (with optional Ken Burns anchor image)."""
    w, h = bg.size
    base_scale = min(w, h)
    frame = bg.copy().convert("RGBA")

    # Optional Ken Burns smooth zoom on bound anchor/reference image
    if anchor_img is not None:
        zoom = 1.0 + 0.08 * ease_in_out_quad(progress)
        zw, zh = int(w * zoom), int(h * zoom)
        fitted = ImageOps.fit(anchor_img.convert("RGB"), (zw, zh), method=Image.Resampling.LANCZOS)
        left = int((zw - w) * (0.35 + 0.30 * progress))
        top = (zh - h) // 2
        cropped = fitted.crop((left, top, left + w, top + h)).convert("RGBA")
        # Subtle dark cinema scrim so storyboard HUD remains crisp and readable
        scrim = Image.new("RGBA", (w, h), (7, 10, 18, 128))
        frame = Image.alpha_composite(cropped, scrim)

    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    pad_x = int(w * 0.055)
    pad_y = int(h * 0.055)
    shot_badge = str(payload.get("shot_badge") or "ANIMATIC · $0 预演")
    title = str(payload.get("title") or "分镜预演镜头")
    meta_line = str(payload.get("meta") or "AI VIDEO PREVIS")
    action_prompt = str(payload.get("action_prompt") or "")
    camera_note = str(payload.get("camera_note") or "")
    dialogue = str(payload.get("dialogue") or "")

    # Storyboard corner viewfinders
    corner = int(min(w, h) * 0.035)
    c_col = (249, 115, 22, 180)
    draw.line([(pad_x, pad_y), (pad_x + corner, pad_y)], fill=c_col, width=3)
    draw.line([(pad_x, pad_y), (pad_x, pad_y + corner)], fill=c_col, width=3)
    draw.line([(w - pad_x, pad_y), (w - pad_x - corner, pad_y)], fill=c_col, width=3)
    draw.line([(w - pad_x, pad_y), (w - pad_x, pad_y + corner)], fill=c_col, width=3)

    # Top HUD bar
    fade = ease_out_cubic(min(1.0, progress / 0.15))
    a_val = int(255 * fade)
    b_w = min(int(w * 0.45), _text_width(draw, shot_badge, fonts["small_bold"]) + 36)
    draw_rounded_card(
        ov,
        (pad_x + 14, pad_y + 14, pad_x + 14 + b_w, pad_y + 14 + int(base_scale * 0.052)),
        radius=10,
        fill=(249, 115, 22, int(210 * fade)),
    )
    draw.text((pad_x + 30, pad_y + 22), shot_badge, font=fonts["small_bold"], fill=(255, 255, 255, a_val))

    m_fit, m_font = fit_single_line(draw, meta_line, int(base_scale * 0.022), int(w * 0.45), bold=True)
    mb = draw.textbbox((0, 0), m_fit, font=m_font)
    draw.text((w - pad_x - 18 - (mb[2] - mb[0]), pad_y + 22), m_fit, font=m_font, fill=(203, 213, 225, a_val))

    # Central storyboard card when no anchor image, or floating lower-mid card when anchor exists
    card_top = int(h * (0.48 if anchor_img is not None else 0.24))
    card_bot = int(h * (0.76 if h > w else 0.80))
    usable_w = w - pad_x * 2 - 28
    draw_rounded_card(
        ov,
        (pad_x + 14, card_top, w - pad_x - 14, card_bot),
        radius=18,
        fill=(11, 15, 26, 205),
        outline=(255, 255, 255, 42),
        width=2,
    )
    t_fit, t_font = fit_single_line(draw, title, int(base_scale * 0.044), usable_w - 48, bold=True)
    draw.text((pad_x + 38, card_top + 22), t_fit, font=t_font, fill=(248, 250, 252, a_val))

    cursor_y = card_top + int(base_scale * 0.095)
    if camera_note:
        c_fit, c_font = fit_single_line(draw, f"运镜/光影：{camera_note}", int(base_scale * 0.023), usable_w - 48, bold=False)
        draw.text((pad_x + 38, cursor_y), c_fit, font=c_font, fill=(125, 211, 252, a_val))
        cursor_y += int(base_scale * 0.042)

    if action_prompt:
        act_lines = wrap_text(draw, action_prompt, fonts["body"], usable_w - 48)
        for ln in act_lines[:3]:
            if cursor_y + int(base_scale * 0.04) > card_bot - 16:
                break
            draw.text((pad_x + 38, cursor_y), ln, font=fonts["body"], fill=(226, 232, 240, a_val))
            cursor_y += int(base_scale * 0.040)

    # Progress timeline bar along bottom of card
    bar_y = card_bot - 14
    draw.rounded_rectangle((pad_x + 38, bar_y, w - pad_x - 38, bar_y + 6), radius=3, fill=(255, 255, 255, 36))
    fill_w = max(8, int((w - pad_x * 2 - 76) * clamp(progress)))
    draw.rounded_rectangle((pad_x + 38, bar_y, pad_x + 38 + fill_w, bar_y + 6), radius=3, fill=(249, 115, 22, 230))

    # Optional dialogue preview strip if subtitles aren't separately burned
    if dialogue and payload.get("show_inline_dialogue"):
        d_fit, d_font = fit_single_line(draw, dialogue, int(base_scale * 0.026), usable_w, bold=True)
        db = draw.textbbox((0, 0), d_fit, font=d_font)
        dy = int(h * (0.80 if h > w else 0.86))
        draw.text(((w - (db[2] - db[0])) // 2, dy), d_fit, font=d_font, fill=(254, 240, 138, a_val))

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
    """Render one of the 7 pure-code motion graphics / animatic templates atomically to MP4."""
    tpl = template if template in SUPPORTED_TEMPLATES else "formula_steps"
    width, height = resolve_dimensions(aspect_ratio, resolution)
    dur = max(0.8, float(duration))
    target_fps = max(15, int(fps))
    total_frames = max(1, int(round(dur * target_fps)))

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = make_sibling_tmp_path(dest, suffix=".mp4")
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
        "-video_track_timescale",
        "90000",
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(tmp_out),
    ]

    with subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    ) as proc:
        assert proc.stdin is not None
        try:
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
                    elif tpl == "animatic_card":
                        img = _render_frame_animatic_card(bg, progress, payload, fonts, embedded_img)
                    else:
                        img = _render_frame_cinematic_title(bg, progress, payload, fonts)
                    proc.stdin.write(img.tobytes())
            except BrokenPipeError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            stderr_bytes = proc.stderr.read() if proc.stderr else b""
            if proc.stderr:
                proc.stderr.close()
            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(
                    f"FFmpeg motion render failed (exit {rc}): {stderr_bytes.decode('utf-8', errors='replace')[-600:]}"
                )
            os.replace(tmp_out, dest)
        except BaseException:
            try:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
            except Exception:
                pass
            tmp_out.unlink(missing_ok=True)
            raise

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
