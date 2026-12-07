"""Pure-code 60fps vector-crisp motion graphics & $0 animatic renderer (Pillow + FFmpeg pipe)."""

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
    ("16:9", "1080p"): (1920, 1080), ("16:9", "720p"): (1280, 720), ("16:9", "480p"): (854, 480),
    ("9:16", "1080p"): (1080, 1920), ("9:16", "720p"): (720, 1280), ("9:16", "480p"): (480, 854),
    ("21:9", "1080p"): (2520, 1080), ("21:9", "720p"): (1680, 720), ("21:9", "480p"): (1120, 480),
    ("1:1", "1080p"): (1080, 1080), ("1:1", "720p"): (720, 720), ("1:1", "480p"): (480, 480),
}

SUPPORTED_TEMPLATES = (
    "formula_steps", "concept_diagram", "quiz_recap", "spec_callout", "price_cta", "cinematic_title", "animatic_card",
)

_WRAP_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+(?:['’.\-:/][A-Za-z0-9_]+)*|\s+|.")
_MEASURE_DRAW = ImageDraw.Draw(Image.new("RGBA", (4, 4)))

_BG_SPECS: dict[str, tuple[Any, ...]] = {
    "formula_steps": ((10, 16, 32), (17, 29, 54), (48, 26, (148, 163, 184, 14)), ((0.16, 0.14, 0.28, (56, 189, 248), 42), (0.86, 0.85, 0.30, (249, 115, 22), 36))),
    "concept_diagram": ((12, 20, 38), (15, 36, 48), (56, 24, (255, 255, 255, 10)), ((0.80, 0.18, 0.30, (16, 185, 129), 40),)),
    "quiz_recap": ((24, 16, 48), (12, 18, 36), None, ((0.50, 0.20, 0.35, (139, 92, 246), 46),)),
    "spec_callout": ((14, 15, 22), (24, 20, 34), None, ((0.50, 0.45, 0.38, (249, 115, 22), 48), (0.20, 0.18, 0.25, (99, 102, 241), 36))),
    "price_cta": ((28, 11, 18), (15, 12, 24), None, ((0.50, 0.42, 0.42, (249, 115, 22), 62), (0.85, 0.15, 0.25, (236, 72, 153), 46))),
    "animatic_card": ((12, 15, 24), (20, 25, 39), (48, 22, (148, 163, 184, 16)), ((0.82, 0.22, 0.28, (249, 115, 22), 36),)),
    "cinematic_title": ((6, 7, 11), (13, 14, 22), None, ((0.50, 0.50, 0.34, (217, 119, 6), 34),)),
}


def resolve_ffmpeg_bin(name: str = "ffmpeg") -> str:
    if (env_ovr := os.environ.get(f"AVT_{name.upper()}_BIN")) and Path(env_ovr).exists():
        return env_ovr
    if found := shutil.which(name):
        return found
    for cand in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", f"/usr/bin/{name}"):
        if Path(cand).exists():
            return cand
    raise FileNotFoundError(f"'{name}' binary not found. Please install FFmpeg (e.g. brew install ffmpeg).")


@functools.lru_cache(maxsize=8)
def _detect_cjk_font_cached(env_font: str | None) -> dict[str, Any]:
    if env_font and Path(env_font).exists():
        return {"path": env_font, "family": Path(env_font).stem, "cjk_ready": True}
    for path, family in CJK_FONT_CANDIDATES:
        if Path(path).exists():
            return {"path": path, "family": family, "cjk_ready": family != "DejaVu Sans"}
    if fc_match := shutil.which("fc-match"):
        try:
            proc = subprocess.run([fc_match, "-f", "%{file}\n%{family}", ":lang=zh"], capture_output=True, text=True, timeout=3)
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
            if len(lines) >= 2 and Path(lines[0]).exists():
                return {"path": lines[0], "family": lines[1].split(",")[0], "cjk_ready": True}
        except Exception:
            pass
    return {"path": None, "family": "Sans", "cjk_ready": False}


def detect_cjk_font_info() -> dict[str, Any]:
    return _detect_cjk_font_cached(os.environ.get("AVT_CJK_FONT"))


def find_cjk_font_path() -> str | None:
    return detect_cjk_font_info()["path"]


def detect_cjk_font_family() -> str:
    return str(detect_cjk_font_info()["family"])


@functools.lru_cache(maxsize=96)
def _load_font_cached(font_path: str | None, size: int, bold: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path:
        for idx in ((2, 1, 0) if (bold and font_path.endswith(".ttc")) else (0,)):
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
    return 1.0 - (1.0 - clamp(t)) ** 3


def ease_out_back(t: float) -> float:
    x = clamp(t)
    return 1.0 + 2.70158 * ((x - 1.0) ** 3) + 1.70158 * ((x - 1.0) ** 2)


def ease_in_out_quad(t: float) -> float:
    x = clamp(t)
    return 2 * x * x if x < 0.5 else 1 - ((-2 * x + 2) ** 2) / 2


def lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    x = clamp(t)
    return (int(c1[0] + (c2[0] - c1[0]) * x), int(c1[1] + (c2[1] - c1[1]) * x), int(c1[2] + (c2[2] - c1[2]) * x))


def make_vertical_gradient(width: int, height: int, top_rgb: tuple[int, int, int], bottom_rgb: tuple[int, int, int]) -> Image.Image:
    denom = max(1, height - 1)
    r0, g0, b0 = top_rgb
    dr, dg, db = bottom_rgb[0] - r0, bottom_rgb[1] - g0, bottom_rgb[2] - b0
    buf = bytearray(height * 3)
    for y in range(height):
        t, off = y / denom, y * 3
        buf[off], buf[off + 1], buf[off + 2] = int(r0 + dr * t), int(g0 + dg * t), int(b0 + db * t)
    return Image.frombytes("RGB", (1, height), bytes(buf)).resize((width, height), Image.Resampling.BILINEAR)


def add_subtle_grid(img: Image.Image, spacing: int = 64, color: tuple[int, int, int, int] = (255, 255, 255, 12)) -> Image.Image:
    base = img.convert("RGBA")
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw, (w, h) = ImageDraw.Draw(ov), base.size
    for x in range(0, w, spacing):
        draw.line([(x, 0), (x, h)], fill=color, width=1)
    for y in range(0, h, spacing):
        draw.line([(0, y), (w, y)], fill=color, width=1)
    return Image.alpha_composite(base, ov)


def draw_glow_orb(canvas: Image.Image, center: tuple[int, int], radius: int, rgb: tuple[int, int, int], alpha: int = 55) -> Image.Image:
    ov = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    cx, cy = center
    ImageDraw.Draw(ov).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(*rgb, alpha))
    return Image.alpha_composite(canvas.convert("RGBA"), ov.filter(ImageFilter.GaussianBlur(radius=max(16, radius // 2))))


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: Any) -> int:
    if not text:
        return 0
    b = draw.textbbox((0, 0), text, font=font)
    return max(0, b[2] - b[0])


_WRAP_CACHE: dict[tuple[Any, ...], tuple[str, ...]] = {}


def _compute_wrap_text(text: str, limit: int, font: Any) -> tuple[str, ...]:
    draw, lines = _MEASURE_DRAW, []
    for paragraph in text.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for tok in _WRAP_TOKEN_RE.findall(paragraph):
            if not current and tok.isspace():
                continue
            if _text_width(draw, current + tok, font) <= limit:
                current += tok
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
    txt, limit = str(text or ""), max(40, int(max_width))
    key = (getattr(font, "path", None), getattr(font, "size", 0), getattr(font, "index", 0), txt, limit)
    if (hit := _WRAP_CACHE.get(key)) is not None:
        return list(hit)
    res = _compute_wrap_text(txt, limit, font)
    if len(_WRAP_CACHE) >= 2048:
        _WRAP_CACHE.clear()
    _WRAP_CACHE[key] = res
    return list(res)


@functools.lru_cache(maxsize=2048)
def _fit_single_line_cached(font_path: str | None, txt: str, base_size: int, max_width: int, bold: bool, min_size: int) -> tuple[str, Any]:
    draw, size = _MEASURE_DRAW, max(min_size, int(base_size))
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


def fit_single_line(draw: ImageDraw.ImageDraw, text: str, base_size: int, max_width: int, *, bold: bool = True, min_size: int = 16) -> tuple[str, Any]:
    return _fit_single_line_cached(find_cjk_font_path(), str(text or "").strip(), int(base_size), int(max_width), bool(bold), int(min_size))


def draw_rounded_card(
    overlay: Image.Image, box: tuple[int, int, int, int], radius: int,
    fill: tuple[int, int, int, int], outline: tuple[int, int, int, int] | None = None, width: int = 2,
) -> None:
    ImageDraw.Draw(overlay).rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _new_overlay(bg: Image.Image) -> tuple[int, int, int, Image.Image, ImageDraw.ImageDraw]:
    w, h = bg.size
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return w, h, min(w, h), ov, ImageDraw.Draw(ov)


def _draw_fitted(
    draw: ImageDraw.ImageDraw, x: int, y: int, text: str, base_size: int, max_width: int,
    fill: tuple[int, int, int, int], *, bold: bool = True, min_size: int = 16, center: bool = False,
) -> tuple[int, int, int, int]:
    ft, fn = fit_single_line(draw, text, base_size, max_width, bold=bold, min_size=min_size)
    if center:
        b = draw.textbbox((0, 0), ft, font=fn)
        draw.text((x - (b[2] - b[0]) // 2, y), ft, font=fn, fill=fill)
        return b
    draw.text((x, y), ft, font=fn, fill=fill)
    return draw.textbbox((0, 0), ft, font=fn)


def resolve_dimensions(aspect_ratio: str = "16:9", resolution: str = "1080p") -> tuple[int, int]:
    return RESOLUTION_PRESETS.get((aspect_ratio, resolution)) or {"9:16": (1080, 1920), "21:9": (2520, 1080), "1:1": (1080, 1080)}.get(aspect_ratio, (1920, 1080))


def _load_optional_image(path_str: str | None) -> Image.Image | None:
    if not path_str or not Path(path_str).exists():
        return None
    try:
        with Image.open(path_str) as raw:
            return ImageOps.exif_transpose(raw).convert("RGBA")
    except Exception:
        return None


def _build_background(template: str, width: int, height: int) -> Image.Image:
    top_rgb, bot_rgb, grid, orbs = _BG_SPECS.get(template, _BG_SPECS["cinematic_title"])
    bg = make_vertical_gradient(width, height, top_rgb, bot_rgb)
    if grid is not None:
        bg = add_subtle_grid(bg, spacing=max(grid[0], width // grid[1]), color=grid[2])
    m = min(width, height)
    for fx, fy, fr, rgb, alpha in orbs:
        bg = draw_glow_orb(bg, (int(width * fx), int(height * fy)), int(m * fr), rgb, alpha)
    return bg


def _render_frame_formula_steps(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any]) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    badge, title = str(payload.get("badge") or "核心公式分步推导"), str(payload.get("title") or "数学推导板书")
    steps = list(payload.get("steps") or ["步骤 1：列出已知条件", "步骤 2：逐步消元计算", "步骤 3：得出最终结论"])
    takeaway = str(payload.get("takeaway") or "")
    pad_x, top_y = int(w * 0.065), int(h * 0.075)
    usable_w = w - pad_x * 2

    ht = ease_out_cubic(progress / 0.14)
    hy, ah = top_y + int((1.0 - ht) * 24), int(255 * ht)
    bw = min(usable_w, max(int(w * 0.22), _text_width(draw, badge, fonts["small_bold"]) + 38))
    draw_rounded_card(ov, (pad_x, hy, pad_x + bw, hy + int(h * 0.045)), 12, (249, 115, 22, int(48 * ht)), (251, 146, 60, int(190 * ht)))
    draw.text((pad_x + 18, hy + int(h * 0.01)), badge, font=fonts["small_bold"], fill=(253, 186, 116, ah))
    _draw_fitted(draw, pad_x, hy + int(h * 0.06), title, int(bs * 0.055), usable_w, (248, 250, 252, ah))

    line_y = top_y + int(h * 0.145)
    draw.rectangle((pad_x, line_y, pad_x + int(usable_w * ease_out_cubic(progress / 0.18)), line_y + 3), fill=(56, 189, 248, 190))

    n, gap = max(1, len(steps)), int(h * 0.022)
    card_h = min(int(h * 0.155), max(64, (int(h * (0.62 if takeaway else 0.72)) - gap * (n - 1)) // n))
    start_y, step_span = line_y + int(h * 0.035), 0.68 / n
    active_idx = min(n - 1, int(max(0.0, progress - 0.10) / max(0.05, step_span)))

    for i, step in enumerate(steps):
        if (st_t := ease_out_cubic((progress - (0.10 + i * step_span)) / 0.14)) <= 0.001:
            continue
        is_act, xs = i == active_idx, int((1.0 - st_t) * 60)
        x1, x2, y1 = pad_x + xs, w - pad_x + xs, start_y + i * (card_h + gap)
        y2 = y1 + card_h
        fill = (250, 204, 21, int(28 * st_t)) if is_act else (30, 41, 59, int(195 * st_t))
        outl = (250, 204, 21, int(235 * st_t)) if is_act else (148, 163, 184, int(90 * st_t))
        nbg = (250, 204, 21, int(245 * st_t)) if is_act else (16, 185, 129, int(220 * st_t))
        nfg = (15, 23, 42, int(255 * st_t)) if is_act else (255, 255, 255, int(255 * st_t))
        tcol = (254, 249, 195, int(255 * st_t)) if is_act else (226, 232, 240, int(240 * st_t))
        draw_rounded_card(ov, (x1, y1, x2, y2), 16, fill, outl, 3 if is_act else 2)
        br, cx, cy = min(28, card_h // 3), x1 + 48, (y1 + y2) // 2
        draw.ellipse((cx - br, cy - br, cx + br, cy + br), fill=nbg)
        lbl = f"{i + 1}" if is_act else "✓"
        nb = draw.textbbox((0, 0), lbl, font=fonts["h3"])
        draw.text((cx - (nb[2] - nb[0]) // 2, cy - (nb[3] - nb[1]) // 2 - 4), lbl, font=fonts["h3"], fill=nfg)
        m_txt = str(step.get("expr") or step.get("text") or "") if isinstance(step, dict) else str(step)
        n_txt = str(step.get("note") or "") if isinstance(step, dict) else ""
        smw = max(120, (x2 - x1) - 122)
        _draw_fitted(draw, x1 + 98, y1 + int(card_h * (0.20 if n_txt else 0.30)), m_txt, int(bs * 0.036), smw, tcol)
        if n_txt:
            _draw_fitted(draw, x1 + 98, y1 + int(card_h * 0.60), n_txt, int(bs * 0.022), smw, (148, 163, 184, int(235 * st_t)), bold=False, min_size=14)

    if takeaway and (tk_t := ease_out_back((progress - 0.78) / 0.16)) > 0.01:
        y2, ck = h - int(h * 0.065), clamp(tk_t)
        y1 = y2 - int(h * 0.095)
        draw_rounded_card(ov, (pad_x, y1, w - pad_x, y2), 16, (16, 185, 129, int(36 * ck)), (52, 211, 153, int(220 * ck)))
        _draw_fitted(draw, pad_x + 28, y1 + int((y2 - y1) * 0.28), f"★ 记忆口诀：{takeaway}", int(bs * 0.032), usable_w - 56, (167, 243, 208, int(255 * ck)))
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_concept_diagram(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any], embedded_img: Image.Image | None = None) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    nodes = list(payload.get("nodes") or [{"title": "概念 A", "detail": "核心特征与生活比喻"}, {"title": "概念 B", "detail": "对比差异与解题切入点"}, {"title": "规律总结", "detail": "一招通用的判断方法"}])
    pad_x = int(w * 0.06)
    usable_w = w - pad_x * 2 - (int(bs * 0.20) if embedded_img is not None else 0)
    ht = ease_out_cubic(progress / 0.16)
    _draw_fitted(draw, pad_x, int(h * 0.07), str(payload.get("title") or "核心知识图谱"), int(bs * 0.055), usable_w, (248, 250, 252, int(255 * ht)))
    _draw_fitted(draw, pad_x, int(h * 0.145), str(payload.get("subtitle") or "结构化思维拆解"), int(bs * 0.028), usable_w, (125, 211, 252, int(235 * ht)), bold=False)

    if embedded_img is not None:
        sz = max(48, int(bs * 0.18 * (0.92 + 0.08 * ease_out_cubic(progress))))
        thumb = ImageOps.fit(embedded_img, (sz, sz), method=Image.Resampling.LANCZOS)
        mask = Image.new("L", (sz, sz), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, sz - 1, sz - 1), fill=255)
        px, py = w - pad_x - sz, int(h * 0.05)
        ov.paste(thumb, (px, py), mask)
        draw.ellipse((px - 3, py - 3, px + sz + 3, py + sz + 3), outline=(56, 189, 248, 220), width=4)

    n, vertical, top, bot = max(1, min(len(nodes), 4)), h > w, int(h * 0.25), int(h * 0.86)
    palette = ((56, 189, 248), (249, 115, 22), (52, 211, 153), (167, 139, 250))
    for i, node in enumerate(nodes[:n]):
        if (nt := ease_out_back((progress - (0.12 + i * 0.16)) / 0.18)) <= 0.01:
            continue
        acc, c = palette[i % len(palette)], clamp(nt)
        if vertical:
            gap = int(h * 0.025)
            ch = (bot - top - gap * (n - 1)) // n
            x1, x2, y1, y2 = pad_x, w - pad_x, top + i * (ch + gap), top + i * (ch + gap) + ch
        else:
            gap = int(w * 0.028)
            cw = (w - pad_x * 2 - gap * (n - 1)) // n
            x1, x2, y1, y2 = pad_x + i * (cw + gap), pad_x + i * (cw + gap) + cw, top, bot
        so, a = int((1.0 - c) * 28), int(c * 255)
        draw_rounded_card(ov, (x1, y1 + so, x2, y2 + so), 20, (15, 23, 42, int(215 * c)), (*acc, int(210 * c)), 3)
        draw.rounded_rectangle((x1 + 20, y1 + so + 20, x1 + 88, y1 + so + 28), radius=4, fill=(*acc, a))
        _draw_fitted(draw, x1 + 22, y1 + so + 46, str(node.get("title") if isinstance(node, dict) else node), int(bs * 0.040), (x2 - x1) - 44, (248, 250, 252, a))
        ty = y1 + so + 116
        for line in wrap_text(draw, str(node.get("detail") if isinstance(node, dict) else ""), fonts["body"], (x2 - x1) - 44)[:5]:
            draw.text((x1 + 22, ty), line, font=fonts["body"], fill=(203, 213, 225, int(a * 0.92)))
            ty += int(bs * 0.044)
        if not vertical and i < n - 1 and nt > 0.7:
            draw.line([(x2 + 4, (y1 + y2) // 2), (x2 + gap - 4, (y1 + y2) // 2)], fill=(148, 163, 184, 180), width=4)
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_quiz_recap(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any]) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    question = str(payload.get("question") or "随堂思考：你能用今天的方法秒算出答案吗？")
    answer = str(payload.get("answer") or "答案揭晓：先假设全抬脚，再除以脚数差！")
    recap = str(payload.get("recap") or "记住口诀：总脚减假设，差额除腿差！")
    pad_x, inner_w = int(w * 0.08), (w - int(w * 0.08) * 2) - 68

    qt = ease_out_cubic(progress / 0.15)
    draw_rounded_card(ov, (pad_x, int(h * 0.12), w - pad_x, int(h * 0.42)), 22, (30, 27, 75, int(215 * qt)), (167, 139, 250, int(220 * qt)), 3)
    draw.text((pad_x + 34, int(h * 0.15)), "互动小测 · 倒计时思考", font=fonts["small_bold"], fill=(196, 181, 253, int(255 * qt)))
    qy = int(h * 0.215)
    for line in wrap_text(draw, question, fonts["h2"], inner_w)[:3]:
        draw.text((pad_x + 34, qy), line, font=fonts["h2"], fill=(255, 255, 255, int(255 * qt)))
        qy += int(bs * 0.058)

    bar_y, cd_p = int(h * 0.47), clamp((progress - 0.12) / 0.46)
    draw.rounded_rectangle((pad_x, bar_y, w - pad_x, bar_y + 18), radius=9, fill=(255, 255, 255, 32))
    if (fw := int((w - pad_x * 2) * cd_p)) > 6:
        draw.rounded_rectangle((pad_x, bar_y, pad_x + fw, bar_y + 18), radius=9, fill=(249, 115, 22, 240) if cd_p < 1.0 else (16, 185, 129, 245))

    if progress >= 0.56:
        c = clamp(ease_out_back((progress - 0.56) / 0.18))
        aa = int(c * 255)
        draw_rounded_card(ov, (pad_x, int(h * 0.54), w - pad_x, int(h * 0.74)), 20, (6, 78, 59, int(205 * c)), (52, 211, 153, int(235 * c)), 3)
        draw.text((pad_x + 34, int(h * 0.57)), "✓ 答案揭晓", font=fonts["small_bold"], fill=(110, 231, 183, aa))
        ay = int(h * 0.625)
        for line in wrap_text(draw, answer, fonts["h2"], inner_w)[:2]:
            draw.text((pad_x + 34, ay), line, font=fonts["h2"], fill=(236, 253, 245, aa))
            ay += int(bs * 0.055)

    if progress >= 0.74:
        rt = ease_out_cubic((progress - 0.74) / 0.16)
        draw_rounded_card(ov, (pad_x, int(h * 0.79), w - pad_x, int(h * 0.90)), 16, (250, 204, 21, int(34 * rt)), (250, 204, 21, int(225 * rt)))
        _draw_fitted(draw, pad_x + 34, int(h * 0.822), f"★ 核心总结：{recap}", int(bs * 0.032), inner_w, (254, 240, 138, int(255 * rt)))
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_spec_callout(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any], product_img: Image.Image | None = None) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    vertical, pad_x = h > w, int(w * 0.07)
    usable_w = w - pad_x * 2
    specs = list(payload.get("specs") or ["食品级316L内胆", "24小时长效锁温", "轻量便携仅210g", "一键单手直饮"])
    ht = ease_out_cubic(progress / 0.14)
    _draw_fitted(draw, pad_x, int(h * 0.06), str(payload.get("brand") or "旗舰严选 · 实拍锁定"), int(bs * 0.023), usable_w, (253, 186, 116, int(245 * ht)))
    _draw_fitted(draw, pad_x, int(h * 0.105), str(payload.get("title") or "核心卖点参数拆解"), int(bs * 0.055), usable_w, (255, 255, 255, int(255 * ht)))

    zoom = 1.0 + 0.07 * ease_in_out_quad(progress)
    pbox = (int(w * 0.14), int(h * 0.18), int(w * 0.86), int(h * 0.50)) if vertical else (pad_x, int(h * 0.22), int(w * 0.48), int(h * 0.86))
    pw, ph = pbox[2] - pbox[0], pbox[3] - pbox[1]
    draw_rounded_card(ov, pbox, 24, (255, 255, 255, 16), (249, 115, 22, 160), 3)
    if product_img is not None:
        fitted = ImageOps.contain(product_img, (int((pw - 24) * zoom), int((ph - 24) * zoom)), method=Image.Resampling.LANCZOS)
        crop_box = Image.new("RGBA", (pw - 16, ph - 16), (0, 0, 0, 0))
        crop_box.paste(fitted, ((crop_box.width - fitted.width) // 2, (crop_box.height - fitted.height) // 2), fitted)
        ov.paste(crop_box, (pbox[0] + 8, pbox[1] + 8), crop_box)
    else:
        cx, cy, r = (pbox[0] + pbox[2]) // 2, (pbox[1] + pbox[3]) // 2, int(min(pw, ph) * 0.28 * zoom)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(249, 115, 22, 55), outline=(251, 146, 60, 220), width=4)
        pb = draw.textbbox((0, 0), "PRODUCT", font=fonts["h2"])
        draw.text((cx - (pb[2] - pb[0]) // 2, cy - (pb[3] - pb[1]) // 2), "PRODUCT", font=fonts["h2"], fill=(255, 255, 255, 235))

    sweep_x = int(pbox[0] + (pw + 120) * progress - 60)
    draw.line([(sweep_x, pbox[1] + 10), (sweep_x - 45, pbox[3] - 10)], fill=(255, 255, 255, 45), width=18)

    n = min(4, max(1, len(specs)))
    lx1, lx2, ly1, ly2 = (pad_x, w - pad_x, int(h * 0.54), int(h * 0.77)) if vertical else (int(w * 0.53), w - pad_x, int(h * 0.24), int(h * 0.84))
    gap, pill_h = 18, min(115, max(54, (ly2 - ly1 - 18 * (n - 1)) // n))
    for i, sp in enumerate(specs[:n]):
        if (st := ease_out_back((progress - (0.14 + i * 0.14)) / 0.18)) <= 0.01:
            continue
        c = clamp(st)
        xo, py1 = int((1.0 - c) * 90), ly1 + i * (pill_h + gap)
        draw_rounded_card(ov, (lx1 + xo, py1, lx2 + xo, py1 + pill_h), 18, (15, 23, 42, int(225 * c)), (251, 146, 60, int(200 * c)))
        _draw_fitted(draw, lx1 + xo + 28, py1 + int(pill_h * 0.28), f"✦  {sp}", int(bs * 0.032), max(120, (lx2 - lx1) - 56), (248, 250, 252, int(255 * c)))
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_price_cta(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any]) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    cx, pad_x = w // 2, int(w * 0.08)
    usable_w = w - pad_x * 2
    perks = list(payload.get("perks") or ["顺丰包邮", "30天无忧退换", "限时赠替换装"])

    _draw_fitted(draw, cx, int(h * 0.14), str(payload.get("headline") or "限时福利 · 立即抢购"), int(bs * 0.055), usable_w, (254, 240, 138, int(255 * ease_out_cubic(progress / 0.14))), center=True)
    ctop, cbot, c = int(h * 0.24), int(h * 0.58), clamp(ease_out_back((progress - 0.08) / 0.18))
    draw_rounded_card(ov, (pad_x, ctop, w - pad_x, cbot), 28, (24, 18, 36, int(230 * c)), (249, 115, 22, int(230 * c)), 4)

    oy = ctop + int((cbot - ctop) * 0.14)
    orig_txt = f"日常价 {payload.get('original_price') or '¥299'}"
    ob = draw.textbbox((0, 0), orig_txt, font=fonts["h2"])
    draw.text((cx - (ob[2] - ob[0]) // 2, oy), orig_txt, font=fonts["h2"], fill=(161, 161, 170, int(240 * c)))
    if (sp := ease_out_cubic((progress - 0.25) / 0.16)) > 0.01:
        sx1, sy = cx - (ob[2] - ob[0]) // 2 - 10, oy + (ob[3] - ob[1]) // 2 + 4
        draw.line([(sx1, sy), (int(sx1 + ((ob[2] - ob[0]) + 20) * sp), sy)], fill=(239, 68, 68, 250), width=6)

    if (dt := ease_out_back((progress - 0.34) / 0.20)) > 0.01:
        _draw_fitted(draw, cx, ctop + int((cbot - ctop) * 0.44), f"到手价  {payload.get('deal_price') or '¥99'}", int(bs * 0.088), usable_w - 48, (251, 146, 60, int(255 * clamp(dt))), center=True)
    if perks and (pt := ease_out_cubic((progress - 0.50) / 0.18)) > 0.01:
        _draw_fitted(draw, cx, int(h * 0.615), "   ·   ".join(str(p) for p in perks[:4]), int(bs * 0.030), usable_w, (167, 243, 208, int(245 * pt)), center=True)
    if (cta_t := ease_out_back((progress - 0.58) / 0.18)) > 0.01:
        cc, bh, by1 = clamp(cta_t), int(bs * 0.092), int(h * 0.675)
        bw = int(usable_w * 0.88 * (1.0 + 0.025 * math.sin(progress * math.pi * 8.0)))
        draw_rounded_card(ov, (cx - bw // 2, by1, cx + bw // 2, by1 + bh), bh // 2, (234, 88, 12, int(245 * cc)), (253, 186, 116, int(240 * cc)), 3)
        cf, cfont = fit_single_line(draw, str(payload.get("cta_text") or "点击左下角小黄车立即锁单 →"), int(bs * 0.032), bw - 44, bold=True)
        cb = draw.textbbox((0, 0), cf, font=cfont)
        draw.text((cx - (cb[2] - cb[0]) // 2, by1 + (bh - (cb[3] - cb[1])) // 2 - 4), cf, font=cfont, fill=(255, 255, 255, int(255 * cc)))
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_cinematic_title(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any]) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    cx, cy, usable_w = w // 2, h // 2, int(w * 0.86)
    vis = ease_out_cubic(progress / 0.22) if progress < 0.22 else (1.0 - ease_in_out_quad((progress - 0.84) / 0.16) if progress > 0.84 else 1.0)
    for i in range(28):
        px = int((((((i * 197 + 43) % 1000) / 1000.0) + progress * 0.08 * (1 if i % 2 == 0 else -1)) % 1.0) * w)
        py = int((((((i * 313 + 71) % 1000) / 1000.0) - progress * (0.12 + (i % 5) * 0.03)) % 1.0) * h)
        r, pa = 2 + (i % 4), int((70 + (i % 4) * 35) * vis)
        draw.ellipse((px - r, py - r, px + r, py + r), fill=(251, 191, 36, pa) if i % 3 != 0 else (249, 115, 22, pa))

    bar_h, a = int(h * 0.115), int(clamp(vis) * 255)
    draw.rectangle((0, 0, w, bar_h), fill=(0, 0, 0, 255))
    draw.rectangle((0, h - bar_h, w, h), fill=(0, 0, 0, 255))
    for text, sz, y_pos, col in (
        (str(payload.get("chapter_label") or "ACT I  ·  THE AWAKENING"), 0.023, cy - int(h * 0.13), (251, 191, 36, int(a * 0.9))),
        (str(payload.get("title") or "苍穹坠落之夜"), 0.088, cy - int(h * 0.055), (254, 243, 199, a)),
        (str(payload.get("subtitle") or "深渊领主 · 莫德凯撒 登场"), 0.032, cy + int(h * 0.08), (203, 213, 225, int(a * 0.9))),
    ):
        _draw_fitted(draw, cx, y_pos, text, int(bs * sz), usable_w, col, center=True)

    rw = int(w * 0.36 * ease_out_cubic(min(1.0, progress / 0.30)))
    draw.rectangle((cx - rw // 2, cy - int(h * 0.075), cx + rw // 2, cy - int(h * 0.075) + 3), fill=(245, 158, 11, int(a * 0.85)))
    if dlg := str(payload.get("dialogue") or ""):
        df, dfn = fit_single_line(draw, dlg, int(bs * 0.028), usable_w, bold=False)
        db = draw.textbbox((0, 0), df, font=dfn)
        draw.text((cx - (db[2] - db[0]) // 2, h - bar_h + (bar_h - (db[3] - db[1])) // 2 - 4), df, font=dfn, fill=(241, 245, 249, a))
    return Image.alpha_composite(bg.copy(), ov).convert("RGB")


def _render_frame_animatic_card(bg: Image.Image, progress: float, payload: dict[str, Any], fonts: dict[str, Any], anchor_img: Image.Image | None = None) -> Image.Image:
    w, h, bs, ov, draw = _new_overlay(bg)
    frame = bg.copy().convert("RGBA")
    if anchor_img is not None:
        zoom = 1.0 + 0.08 * ease_in_out_quad(progress)
        zw, zh = int(w * zoom), int(h * zoom)
        fitted = ImageOps.fit(anchor_img.convert("RGB"), (zw, zh), method=Image.Resampling.LANCZOS)
        left, top = int((zw - w) * (0.35 + 0.30 * progress)), (zh - h) // 2
        frame = Image.alpha_composite(fitted.crop((left, top, left + w, top + h)).convert("RGBA"), Image.new("RGBA", (w, h), (7, 10, 18, 128)))

    pad_x, pad_y, corner = int(w * 0.055), int(h * 0.055), int(bs * 0.035)
    for seg in (
        [(pad_x, pad_y), (pad_x + corner, pad_y)], [(pad_x, pad_y), (pad_x, pad_y + corner)],
        [(w - pad_x, pad_y), (w - pad_x - corner, pad_y)], [(w - pad_x, pad_y), (w - pad_x, pad_y + corner)],
    ):
        draw.line(seg, fill=(249, 115, 22, 180), width=3)

    fade = ease_out_cubic(min(1.0, progress / 0.15))
    av, badge = int(255 * fade), str(payload.get("shot_badge") or "ANIMATIC · $0 预演")
    bw = min(int(w * 0.45), _text_width(draw, badge, fonts["small_bold"]) + 36)
    draw_rounded_card(ov, (pad_x + 14, pad_y + 14, pad_x + 14 + bw, pad_y + 14 + int(bs * 0.052)), 10, (249, 115, 22, int(210 * fade)))
    draw.text((pad_x + 30, pad_y + 22), badge, font=fonts["small_bold"], fill=(255, 255, 255, av))

    mf, mfont = fit_single_line(draw, str(payload.get("meta") or "AI VIDEO PREVIS"), int(bs * 0.022), int(w * 0.45), bold=True)
    mb = draw.textbbox((0, 0), mf, font=mfont)
    draw.text((w - pad_x - 18 - (mb[2] - mb[0]), pad_y + 22), mf, font=mfont, fill=(203, 213, 225, av))

    ctop, cbot, usable_w = int(h * (0.48 if anchor_img is not None else 0.24)), int(h * (0.76 if h > w else 0.80)), w - pad_x * 2 - 28
    draw_rounded_card(ov, (pad_x + 14, ctop, w - pad_x - 14, cbot), 18, (11, 15, 26, 205), (255, 255, 255, 42))
    _draw_fitted(draw, pad_x + 38, ctop + 22, str(payload.get("title") or "分镜预演镜头"), int(bs * 0.044), usable_w - 48, (248, 250, 252, av))

    cy = ctop + int(bs * 0.095)
    if cam := str(payload.get("camera_note") or ""):
        _draw_fitted(draw, pad_x + 38, cy, f"运镜/光影：{cam}", int(bs * 0.023), usable_w - 48, (125, 211, 252, av), bold=False)
        cy += int(bs * 0.042)
    if act := str(payload.get("action_prompt") or ""):
        for ln in wrap_text(draw, act, fonts["body"], usable_w - 48)[:3]:
            if cy + int(bs * 0.04) > cbot - 16:
                break
            draw.text((pad_x + 38, cy), ln, font=fonts["body"], fill=(226, 232, 240, av))
            cy += int(bs * 0.040)

    by = cbot - 14
    draw.rounded_rectangle((pad_x + 38, by, w - pad_x - 38, by + 6), radius=3, fill=(255, 255, 255, 36))
    draw.rounded_rectangle((pad_x + 38, by, pad_x + 38 + max(8, int((w - pad_x * 2 - 76) * clamp(progress))), by + 6), radius=3, fill=(249, 115, 22, 230))
    if (dlg := str(payload.get("dialogue") or "")) and payload.get("show_inline_dialogue"):
        _draw_fitted(draw, w // 2, int(h * (0.80 if h > w else 0.86)), dlg, int(bs * 0.026), usable_w, (254, 240, 138, av), center=True)
    return Image.alpha_composite(frame, ov).convert("RGB")


def render_motion_card(
    *, template: str, payload: dict[str, Any], output_path: Path, duration: float = 4.0,
    aspect_ratio: str = "16:9", resolution: str = "1080p", fps: int = 60,
) -> dict[str, Any]:
    """Render one of the 7 pure-code motion graphics / animatic templates atomically to MP4."""
    tpl = template if template in SUPPORTED_TEMPLATES else "formula_steps"
    width, height = resolve_dimensions(aspect_ratio, resolution)
    dur, target_fps = max(0.8, float(duration)), max(15, int(fps))
    total_frames = max(1, int(round(dur * target_fps)))
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_out, bs = make_sibling_tmp_path(dest, suffix=".mp4"), min(width, height)
    fonts = {
        k: load_font(int(bs * frac), bold=bold)
        for k, frac, bold in (("giant", 0.088, True), ("h1", 0.055, True), ("h2", 0.040, True), ("h3", 0.032, True), ("formula", 0.036, True), ("body", 0.028, False), ("small_bold", 0.023, True), ("small", 0.022, False))
    }
    bg, embedded_img = _build_background(tpl, width, height), _load_optional_image(payload.get("image_path") or payload.get("avatar_path"))
    render_fn = {
        "formula_steps": lambda p: _render_frame_formula_steps(bg, p, payload, fonts),
        "concept_diagram": lambda p: _render_frame_concept_diagram(bg, p, payload, fonts, embedded_img),
        "quiz_recap": lambda p: _render_frame_quiz_recap(bg, p, payload, fonts),
        "spec_callout": lambda p: _render_frame_spec_callout(bg, p, payload, fonts, embedded_img),
        "price_cta": lambda p: _render_frame_price_cta(bg, p, payload, fonts),
        "animatic_card": lambda p: _render_frame_animatic_card(bg, p, payload, fonts, embedded_img),
        "cinematic_title": lambda p: _render_frame_cinematic_title(bg, p, payload, fonts),
    }[tpl]
    cmd = [
        resolve_ffmpeg_bin("ffmpeg"), "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(target_fps), "-i", "pipe:0",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-video_track_timescale", "90000",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k", "-movflags", "+faststart", "-shortest", str(tmp_out),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
        assert proc.stdin is not None
        try:
            try:
                denom = float(max(1, total_frames - 1))
                for idx in range(total_frames):
                    proc.stdin.write(render_fn(idx / denom).tobytes())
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
            if (rc := proc.wait()) != 0:
                raise RuntimeError(f"FFmpeg motion render failed (exit {rc}): {stderr_bytes.decode('utf-8', errors='replace')[-600:]}")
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
    return {"template": tpl, "output_path": str(dest), "width": width, "height": height, "fps": target_fps, "duration": round(dur, 3), "frames": total_frames, "cost": 0.0}
