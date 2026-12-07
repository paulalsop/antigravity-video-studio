"""FFmpeg mastering pipeline: spec normalization, EBU R128 loudnorm, ducking, ASS/SRT/VTT subtitles,
platform delivery presets, cover extraction, $0 animatic preview & chapter incremental caching."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from errors import atomic_copy_file, atomic_write_json, atomic_write_text, make_sibling_tmp_path
from motion_renderer import (
    detect_cjk_font_family,
    load_font,
    render_motion_card,
    resolve_dimensions,
    resolve_ffmpeg_bin,
    wrap_text,
)

logger = logging.getLogger("avt.composer")

# One-click commercial multi-platform delivery presets.
PLATFORM_PRESETS: dict[str, dict[str, Any]] = {
    "douyin_9x16": {
        "id": "douyin_9x16",
        "label": "抖音 / 小红书 / Reels (9:16 竖屏)",
        "aspect_ratio": "9:16",
        "resolution": "1080p",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "crf": "19",
        "maxrate": "10M",
        "bufsize": "16M",
        "loudnorm_i": -14.0,
        "loudnorm_tp": -1.5,
        "loudnorm_lra": 9.0,
        "safe_zone": "douyin_9x16",
    },
    "bilibili_16x9": {
        "id": "bilibili_16x9",
        "label": "B站 / YouTube / 精品网课 (16:9 横屏)",
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "crf": "18",
        "maxrate": "12M",
        "bufsize": "20M",
        "loudnorm_i": -16.0,
        "loudnorm_tp": -1.5,
        "loudnorm_lra": 11.0,
        "safe_zone": "subtitle_16x9",
    },
    "cinema_21x9": {
        "id": "cinema_21x9",
        "label": "宽银幕电影 / 游戏 CG (21:9 影院)",
        "aspect_ratio": "21:9",
        "resolution": "1080p",
        "width": 2520,
        "height": 1080,
        "fps": 24,
        "crf": "17",
        "maxrate": "18M",
        "bufsize": "28M",
        "loudnorm_i": -16.0,
        "loudnorm_tp": -1.5,
        "loudnorm_lra": 11.0,
        "safe_zone": "cinema_21x9",
    },
    "square_1x1": {
        "id": "square_1x1",
        "label": "信息流 / 社群 / 电商主图 (1:1 方屏)",
        "aspect_ratio": "1:1",
        "resolution": "1080p",
        "width": 1080,
        "height": 1080,
        "fps": 30,
        "crf": "19",
        "maxrate": "8M",
        "bufsize": "14M",
        "loudnorm_i": -15.0,
        "loudnorm_tp": -1.5,
        "loudnorm_lra": 10.0,
        "safe_zone": "square_1x1",
    },
}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;，,])\s*")


@dataclass
class SubtitleSegment:
    start: float
    end: float
    text: str


def probe_media(path: Path) -> dict[str, Any]:
    """Run ffprobe and return structured video/audio stream metadata with clear diagnostics."""
    ffprobe = resolve_ffmpeg_bin("ffprobe")
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Media file not found for ffprobe: {p}")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            str(p),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {p.name}: {(proc.stderr or '')[-400:]}")
    info = json.loads(proc.stdout or "{}")
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    fmt = info.get("format") or {}

    fps = 0.0
    if v_stream:
        rate_str = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "0/1"
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            if float(den) > 0:
                fps = round(float(num) / float(den), 3)
        else:
            fps = float(rate_str)

    duration = float(fmt.get("duration") or (v_stream or {}).get("duration") or (a_stream or {}).get("duration") or 0.0)
    return {
        "path": str(p),
        "duration": round(duration, 3),
        "size_bytes": int(fmt.get("size") or p.stat().st_size),
        "width": int(v_stream.get("width", 0)) if v_stream else 0,
        "height": int(v_stream.get("height", 0)) if v_stream else 0,
        "fps": fps,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "pix_fmt": v_stream.get("pix_fmt") if v_stream else None,
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "sample_rate": int(a_stream.get("sample_rate", 0)) if a_stream else 0,
        "channels": int(a_stream.get("channels", 0)) if a_stream else 0,
        "chapters": info.get("chapters") or [],
    }


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = resolve_ffmpeg_bin("ffmpeg")
    proc = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        diag = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise RuntimeError(f"FFmpeg command failed (exit {proc.returncode}): {diag}")


@functools.lru_cache(maxsize=8)
def _ffmpeg_filters_output(ffmpeg_bin: str) -> str:
    proc = subprocess.run([ffmpeg_bin, "-hide_banner", "-filters"], capture_output=True, text=True, check=True)
    return proc.stdout


def _ffmpeg_has_filter(filter_name: str) -> bool:
    try:
        return f" {filter_name} " in _ffmpeg_filters_output(resolve_ffmpeg_bin("ffmpeg"))
    except Exception:
        return False


def _display_units(text: str) -> float:
    """Estimate visual width units (CJK ~ 1.0, ASCII ~ 0.55) for balanced subtitle pagination."""
    units = 0.0
    for ch in text:
        units += 0.55 if ord(ch) < 128 else 1.0
    return units


def paginate_subtitle_segments(
    segments: list[SubtitleSegment],
    *,
    is_vertical: bool = False,
) -> list[SubtitleSegment]:
    """Split long subtitle lines into readable timed pages in O(L) time (prevents overflow & truncation)."""
    max_units = 24.0 if is_vertical else 38.0
    out: list[SubtitleSegment] = []
    for seg in segments:
        txt = re.sub(r"\s+", " ", (seg.text or "").strip())
        if not txt:
            continue
        if (seg.end - seg.start) < 1.2 or _display_units(txt) <= max_units:
            out.append(SubtitleSegment(start=seg.start, end=seg.end, text=txt))
            continue

        clauses = [c.strip() for c in _SENTENCE_SPLIT_RE.split(txt) if c.strip()]
        pages: list[str] = []
        buf = ""
        buf_u = 0.0
        for cl in clauses:
            cl_u = _display_units(cl)
            if cl_u > max_units:
                if buf:
                    pages.append(buf.strip())
                    buf = ""
                    buf_u = 0.0
                sub_chars: list[str] = []
                sub_u = 0.0
                for ch in cl:
                    ch_u = 0.55 if ord(ch) < 128 else 1.0
                    if sub_u + ch_u > max_units and sub_chars:
                        pages.append("".join(sub_chars).strip())
                        sub_chars = [ch]
                        sub_u = ch_u
                    else:
                        sub_chars.append(ch)
                        sub_u += ch_u
                if sub_chars:
                    buf = "".join(sub_chars)
                    buf_u = sub_u
                continue
            needs_sp = bool(buf and buf[-1].isascii() and cl[0].isascii())
            cand_u = buf_u + (0.55 if needs_sp else 0.0) + cl_u
            if cand_u <= max_units:
                buf = f"{buf} {cl}".strip() if needs_sp else f"{buf}{cl}"
                buf_u = cand_u
            else:
                if buf:
                    pages.append(buf.strip())
                buf = cl
                buf_u = cl_u
        if buf:
            pages.append(buf.strip())

        if len(pages) <= 1:
            out.append(SubtitleSegment(start=seg.start, end=seg.end, text=txt))
            continue

        page_units = [max(1.0, _display_units(p)) for p in pages]
        total_u = sum(page_units)
        span = max(0.4, seg.end - seg.start)
        t_cur = seg.start
        last_idx = len(pages) - 1
        for i, (page, pu) in enumerate(zip(pages, page_units)):
            t_next = seg.end if i == last_idx else min(seg.end, t_cur + span * (pu / total_u))
            out.append(SubtitleSegment(start=round(t_cur, 3), end=round(max(t_cur + 0.25, t_next), 3), text=page))
            t_cur = t_next
    return out


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _format_vtt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def _format_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    h = cs_total // 360000
    m = (cs_total % 360000) // 6000
    s = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def generate_srt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    dest = Path(output_path)
    blocks: list[str] = []
    idx = 1
    for seg in segments:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        blocks.append(f"{idx}\n{_format_srt_time(seg.start)} --> {_format_srt_time(seg.end)}\n{txt}\n")
        idx += 1
    atomic_write_text(dest, "\n".join(blocks))
    return dest


def generate_vtt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    """Generate standard WebVTT (.vtt) external subtitle file for web players, YouTube, Premiere & Jianying."""
    dest = Path(output_path)
    blocks: list[str] = ["WEBVTT\n"]
    idx = 1
    for seg in segments:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        blocks.append(f"{idx}\n{_format_vtt_time(seg.start)} --> {_format_vtt_time(seg.end)}\n{txt}\n")
        idx += 1
    atomic_write_text(dest, "\n".join(blocks))
    return dest


def generate_ass(
    segments: list[SubtitleSegment],
    output_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    aspect_ratio: str = "16:9",
    font_name: str | None = None,
) -> Path:
    """Generate high-contrast CJK ASS subtitles with 9:16 Douyin/Xiaohongshu safe-zone avoidance."""
    dest = Path(output_path)
    eff_font = font_name or detect_cjk_font_family() or "PingFang SC"

    is_vertical = height > width or aspect_ratio == "9:16"
    if is_vertical:
        font_size = max(36, int(width * 0.048))
        margin_l = int(width * 0.06)
        margin_r = int(width * 0.14)  # Leave room for Douyin right-side engagement buttons
        margin_v = int(height * 0.22)  # Avoid Douyin/Xiaohongshu bottom caption overlay
    else:
        font_size = max(32, int(height * 0.048))
        margin_l = int(width * 0.08)
        margin_r = int(width * 0.08)
        margin_v = int(height * 0.055)

    header = f"""[Script Info]
Title: Antigravity Video Studio Subtitles
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: {width}
PlayResY: {height}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{eff_font},{font_size},&H00FFFFFF,&H0000D7FF,&H00101218,&H90000000,-1,0,0,0,100,100,1,0,1,3.2,1.5,2,{margin_l},{margin_r},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for seg in segments:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        events.append(
            f"Dialogue: 0,{_format_ass_time(seg.start)},{_format_ass_time(seg.end)},Default,,0,0,0,,{_escape_ass_text(txt)}"
        )

    atomic_write_text(dest, header + "\n".join(events) + "\n")
    return dest


def extract_video_frame(
    video_path: Path,
    output_path: Path,
    *,
    timestamp: float | None = None,
    quality: int = 2,
) -> Path:
    """Extract a high-definition frame (JPG or PNG) from any video at the specified timestamp (default ~20% hero frame)."""
    src = Path(video_path)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta = probe_media(src)
    dur = max(0.0, float(meta.get("duration") or 0.0))
    if timestamp is None:
        ts = min(max(0.0, dur * 0.2), max(0.0, dur - 0.1)) if dur > 0.2 else 0.0
    else:
        ts = max(0.0, min(float(timestamp), max(0.0, dur - 0.05))) if dur > 0.05 else 0.0

    tmp_out = make_sibling_tmp_path(dest)
    try:
        args = [
            "-ss",
            f"{ts:.3f}",
            "-i",
            str(src),
            "-frames:v",
            "1",
            "-q:v",
            str(max(1, min(31, int(quality)))),
            str(tmp_out),
        ]
        _run_ffmpeg(args)
        if not tmp_out.exists() or tmp_out.stat().st_size == 0:
            # Fallback to very first frame if seek landed past final keyframe
            _run_ffmpeg(["-i", str(src), "-frames:v", "1", "-q:v", str(quality), str(tmp_out)])
        os.replace(tmp_out, dest)
        return dest
    except BaseException:
        tmp_out.unlink(missing_ok=True)
        raise


def extract_last_frame(video_path: Path, output_path: Path) -> Path:
    """Extract the final frame of a video clip for seamless cross-shot chaining."""
    src = Path(video_path)
    dest = Path(output_path)
    meta = probe_media(src)
    dur = max(0.0, float(meta.get("duration") or 0.0))
    ts = max(0.0, dur - 0.08)
    return extract_video_frame(src, dest, timestamp=ts, quality=2)


def normalize_clip(
    input_path: Path,
    output_path: Path,
    *,
    width: int,
    height: int,
    fps: int = 30,
    external_audio_path: Path | None = None,
    crf: str = "19",
    maxrate: str | None = None,
    bufsize: str | None = None,
) -> Path:
    """Normalize arbitrary VFR/heterogeneous clip to uniform resolution, SAR=1, CFR fps, timescale=90000 & 48kHz stereo."""
    src = Path(input_path)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = make_sibling_tmp_path(dest, suffix=".mp4")
    meta = probe_media(src)
    clip_dur = max(0.1, float(meta.get("duration") or 0.0))

    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"setsar=1,fps={fps},format=yuv420p"
    )
    v_enc = [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        "90000",
    ]
    if maxrate:
        v_enc.extend(["-maxrate", maxrate, "-bufsize", bufsize or maxrate])

    a_enc = [
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        "160k",
    ]

    try:
        if external_audio_path and Path(external_audio_path).exists():
            ext_audio = Path(external_audio_path)
            aud_meta = probe_media(ext_audio)
            target_dur = max(clip_dur, float(aud_meta.get("duration") or 0.0))
            pad_extra = max(0.0, target_dur - clip_dur)
            if pad_extra > 0.05:
                vf = f"{vf},tpad=stop_mode=clone:stop_duration={pad_extra:.3f}"
            args = [
                "-i",
                str(src),
                "-i",
                str(ext_audio),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-vf",
                vf,
                "-af",
                "aresample=48000:async=1,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad",
                "-t",
                f"{target_dur:.3f}",
                *v_enc,
                *a_enc,
                str(tmp_out),
            ]
        elif meta["has_audio"]:
            args = [
                "-i",
                str(src),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                vf,
                "-af",
                "aresample=48000:async=1,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad",
                "-t",
                f"{clip_dur:.3f}",
                *v_enc,
                *a_enc,
                str(tmp_out),
            ]
        else:
            # Automatically inject 48kHz stereo silence via anullsrc so concat never fails on silent clips
            args = [
                "-i",
                str(src),
                "-f",
                "lavfi",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-vf",
                vf,
                "-t",
                f"{clip_dur:.3f}",
                *v_enc,
                *a_enc,
                "-shortest",
                str(tmp_out),
            ]

        _run_ffmpeg(args)
        os.replace(tmp_out, dest)
        return dest
    except BaseException:
        tmp_out.unlink(missing_ok=True)
        raise


def _chapter_signature(chapter_clips: list[dict[str, Any]], width: int, height: int, fps: int, preset_id: str = "") -> str:
    h = hashlib.sha256()
    h.update(f"{width}x{height}@{fps}:{preset_id}".encode("utf-8"))
    for item in chapter_clips:
        p = Path(item["video_path"])
        st = p.stat()
        h.update(f"{item['shot_id']}:{p}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
        ext = item.get("external_audio_path")
        if ext and Path(ext).exists():
            est = Path(ext).stat()
            h.update(f"aud:{ext}:{est.st_size}:{est.st_mtime_ns}".encode("utf-8"))
    return h.hexdigest()


def _write_concat_list(paths: list[Path], list_path: Path) -> Path:
    lines = []
    for p in paths:
        escaped = str(p.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    atomic_write_text(list_path, "\n".join(lines) + "\n")
    return list_path


def _build_chapters_metadata_file(chapters_info: list[dict[str, Any]], meta_path: Path) -> Path:
    lines = [";FFMETADATA1"]
    for ch in chapters_info:
        start_ms = int(round(ch["start"] * 1000))
        end_ms = int(round(ch["end"] * 1000))
        title = str(ch["title"]).replace("=", r"\=").replace(";", r"\;").replace("#", r"\#").replace("\n", " ")
        lines.extend(
            [
                "",
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={title}",
            ]
        )
    atomic_write_text(meta_path, "\n".join(lines) + "\n")
    return meta_path


def _render_subtitle_png(
    text: str,
    dest: Path,
    *,
    video_width: int,
    video_height: int,
    is_vertical: bool,
) -> Path:
    """Render a crisp anti-aliased RGBA CJK/English subtitle banner PNG for FFmpeg overlay fallback."""
    font_size = max(32, int(video_width * 0.044)) if is_vertical else max(30, int(video_height * 0.044))
    font = load_font(font_size, bold=True)
    max_text_w = int(video_width * (0.76 if is_vertical else 0.84))
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines = wrap_text(dummy, text.strip(), font, max_text_w)[:3]

    line_sizes = [dummy.textbbox((0, 0), ln, font=font) for ln in lines]
    text_w = max((b[2] - b[0] for b in line_sizes), default=100)
    line_h = max((b[3] - b[1] for b in line_sizes), default=font_size) + 10
    pad_x, pad_y = 26, 14
    box_w = min(video_width - 24, text_w + pad_x * 2)
    box_h = line_h * len(lines) + pad_y * 2

    img = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (0, 0, box_w - 1, box_h - 1),
        radius=14,
        fill=(9, 11, 16, 196),
        outline=(255, 255, 255, 48),
        width=2,
    )
    y = pad_y
    for ln, b in zip(lines, line_sizes):
        lw = b[2] - b[0]
        x = (box_w - lw) // 2
        draw.text(
            (x, y),
            ln,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=3,
            stroke_fill=(12, 15, 22, 240),
        )
        y += line_h
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, format="PNG")
    return dest


def _burn_subtitles_via_png_overlay(
    *,
    clean_mp4: Path,
    meta_file: Path,
    segments: list[SubtitleSegment],
    output_mp4: Path,
    work_dir: Path,
    width: int,
    height: int,
    is_vertical: bool,
    crf: str = "19",
) -> None:
    """Burn CJK subtitles via Pillow PNG banners + batched FFmpeg overlay filter (safe for 45-min courses!)."""
    sub_dir = work_dir / "_sub_pngs"
    sub_dir.mkdir(parents=True, exist_ok=True)

    valid_segs = [s for s in segments if (s.text or "").strip()]
    if not valid_segs:
        atomic_copy_file(clean_mp4, output_mp4)
        return

    y_expr = f"H-h-{int(height * 0.22)}" if is_vertical else f"H-h-{int(height * 0.055)}"
    x_expr = f"(W-w)/2-{int(width * 0.04)}" if is_vertical else "(W-w)/2"

    batch_size = 24
    current_src = clean_mp4
    intermediate_files: list[Path] = []
    try:
        for batch_idx in range(0, len(valid_segs), batch_size):
            batch = valid_segs[batch_idx : batch_idx + batch_size]
            is_last = (batch_idx + batch_size) >= len(valid_segs)
            target_out = make_sibling_tmp_path(output_mp4, suffix=".mp4")
            if not is_last:
                intermediate_files.append(target_out)

            input_args: list[str] = ["-i", str(current_src), "-i", str(meta_file)]
            filter_parts: list[str] = []
            cur_label = "[0:v]"
            for idx, seg in enumerate(batch):
                png_path = _render_subtitle_png(
                    seg.text,
                    sub_dir / f"sub_{batch_idx + idx:04d}.png",
                    video_width=width,
                    video_height=height,
                    is_vertical=is_vertical,
                )
                input_args.extend(["-i", str(png_path)])
                inp_idx = idx + 2
                next_label = "[vout]" if idx == len(batch) - 1 else f"[v{idx}]"
                filter_parts.append(
                    f"{cur_label}[{inp_idx}:v]overlay=x={x_expr}:y={y_expr}:enable='between(t,{seg.start:.3f},{seg.end:.3f})'{next_label}"
                )
                cur_label = next_label

            _run_ffmpeg(
                [
                    *input_args,
                    "-filter_complex",
                    ";".join(filter_parts),
                    "-map",
                    "[vout]",
                    "-map",
                    "0:a:0",
                    "-map_metadata",
                    "1",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    str(crf),
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(target_out),
                ]
            )
            if is_last:
                os.replace(target_out, output_mp4)
            else:
                current_src = target_out
    finally:
        shutil.rmtree(sub_dir, ignore_errors=True)
        for tmp_f in intermediate_files:
            try:
                tmp_f.unlink(missing_ok=True)
            except OSError:
                pass


def _escape_ffmpeg_filter_path(path: Path) -> str:
    s = str(path.resolve())
    return s.replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")


def compose_project_video(
    *,
    project: dict[str, Any],
    project_dir: Path,
    fps: int = 30,
    bgm_path: Path | None = None,
    bgm_volume: float = 0.14,
    enable_loudnorm: bool = True,
    burn_subtitles: bool = True,
    export_chapter_packs: bool = True,
    platform_preset: str | None = None,
) -> dict[str, Any]:
    """Master a multi-chapter project with incremental chapter caching, loudnorm, BGM ducking,
    ASS/SRT/VTT subtitles, platform presets, auto cover.jpg & MP4 chapter bookmarks."""
    pdir = Path(project_dir)
    chapters_dir = pdir / "chapters"
    norm_dir = chapters_dir / "_norm"
    exports_dir = pdir / "exports"
    chapter_packs_dir = exports_dir / "chapters_pack"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    norm_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)

    preset = PLATFORM_PRESETS.get(str(platform_preset or "").strip().lower())
    if preset:
        aspect_ratio = preset["aspect_ratio"]
        width, height = int(preset["width"]), int(preset["height"])
        eff_fps = int(preset["fps"])
        crf = str(preset["crf"])
        maxrate = preset.get("maxrate")
        bufsize = preset.get("bufsize")
        loud_i = float(preset["loudnorm_i"])
        loud_tp = float(preset["loudnorm_tp"])
        loud_lra = float(preset["loudnorm_lra"])
        preset_id = preset["id"]
    else:
        aspect_ratio = str(project.get("aspect_ratio") or "16:9")
        resolution = str(project.get("resolution") or "1080p")
        width, height = resolve_dimensions(aspect_ratio, resolution)
        eff_fps = max(15, int(fps))
        crf = "19"
        maxrate = None
        bufsize = None
        loud_i, loud_tp, loud_lra = -16.0, -1.5, 11.0
        preset_id = "custom"

    slug = str(project.get("slug") or project.get("project_id") or "avt_video")
    is_vertical = height > width or aspect_ratio == "9:16"

    chapter_outputs: list[Path] = []
    chapter_bookmarks: list[dict[str, Any]] = []
    raw_subtitle_segments: list[SubtitleSegment] = []
    reused_chapters: list[str] = []
    rebuilt_chapters: list[str] = []
    cursor = 0.0

    for ch in project.get("chapters") or []:
        ch_id = str(ch["chapter_id"])
        ch_title = str(ch.get("title") or ch_id)
        clips_spec: list[dict[str, Any]] = []
        for sh in ch.get("shots") or []:
            video_path = _resolve_active_shot_video(sh)
            if not video_path or not Path(video_path).exists():
                continue
            clips_spec.append(
                {
                    "shot_id": sh["shot_id"],
                    "video_path": video_path,
                    "dialogue": str(sh.get("dialogue") or "").strip(),
                    "external_audio_path": sh.get("external_audio_path"),
                }
            )
        if not clips_spec:
            continue

        sig = _chapter_signature(clips_spec, width, height, eff_fps, preset_id=preset_id)
        ch_mp4 = chapters_dir / f"{ch_id}.mp4"
        ch_sig_file = chapters_dir / f"{ch_id}.sig.json"

        cached_durations: list[float] | None = None
        if ch_mp4.exists() and ch_sig_file.exists():
            try:
                saved = json.loads(ch_sig_file.read_text(encoding="utf-8"))
                if saved.get("signature") == sig and isinstance(saved.get("shot_durations"), list):
                    cached_durations = [float(x) for x in saved["shot_durations"]]
            except Exception:
                cached_durations = None

        if cached_durations is not None and len(cached_durations) == len(clips_spec):
            reused_chapters.append(ch_id)
            shot_durations = cached_durations
        else:
            rebuilt_chapters.append(ch_id)
            norm_paths: list[Path] = []
            shot_durations = []
            for item in clips_spec:
                norm_out = norm_dir / f"{ch_id}_{item['shot_id']}.mp4"
                ext_aud = Path(item["external_audio_path"]) if item.get("external_audio_path") else None
                normalize_clip(
                    Path(item["video_path"]),
                    norm_out,
                    width=width,
                    height=height,
                    fps=eff_fps,
                    external_audio_path=ext_aud,
                    crf=crf,
                    maxrate=maxrate,
                    bufsize=bufsize,
                )
                norm_paths.append(norm_out)
                shot_durations.append(probe_media(norm_out)["duration"])

            if len(norm_paths) == 1:
                atomic_copy_file(norm_paths[0], ch_mp4)
            else:
                clist = _write_concat_list(norm_paths, chapters_dir / f"{ch_id}_concat.txt")
                tmp_ch = make_sibling_tmp_path(ch_mp4, suffix=".mp4")
                try:
                    _run_ffmpeg(
                        [
                            "-f",
                            "concat",
                            "-safe",
                            "0",
                            "-i",
                            str(clist),
                            "-c",
                            "copy",
                            "-movflags",
                            "+faststart",
                            str(tmp_ch),
                        ]
                    )
                    os.replace(tmp_ch, ch_mp4)
                except BaseException:
                    tmp_ch.unlink(missing_ok=True)
                    raise
            atomic_write_json(ch_sig_file, {"signature": sig, "shot_durations": shot_durations})

        ch_start = cursor
        for item, dur in zip(clips_spec, shot_durations):
            if item["dialogue"]:
                raw_subtitle_segments.append(
                    SubtitleSegment(start=cursor + 0.08, end=max(cursor + 0.4, cursor + dur - 0.08), text=item["dialogue"])
                )
            cursor += dur
        chapter_bookmarks.append({"chapter_id": ch_id, "title": ch_title, "start": ch_start, "end": cursor})
        chapter_outputs.append(ch_mp4)

    if not chapter_outputs:
        raise ValueError("工程中尚无已就绪的视频片段可供合成，请先运行镜头生成、纯代码动效渲染或 $0 预演。")

    subtitle_segments = paginate_subtitle_segments(raw_subtitle_segments, is_vertical=is_vertical)

    # 1. Merge chapters via lossless concat stream copy into raw master
    merged_raw = make_sibling_tmp_path(exports_dir / f"{slug}_merged_raw.mp4", suffix=".mp4")
    try:
        if len(chapter_outputs) == 1:
            atomic_copy_file(chapter_outputs[0], merged_raw)
        else:
            master_list = _write_concat_list(chapter_outputs, exports_dir / "master_concat.txt")
            _run_ffmpeg(
                [
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(master_list),
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(merged_raw),
                ]
            )

        # 2. Generate MP4 chapter metadata + SRT + VTT + ASS subtitle tracks
        meta_file = _build_chapters_metadata_file(chapter_bookmarks, exports_dir / "chapters_meta.txt")
        srt_path = generate_srt(subtitle_segments, exports_dir / f"{slug}.srt")
        vtt_path = generate_vtt(subtitle_segments, exports_dir / f"{slug}.vtt")
        ass_path = generate_ass(
            subtitle_segments,
            exports_dir / f"{slug}.ass",
            width=width,
            height=height,
            aspect_ratio=aspect_ratio,
        )

        # 3. Deliverable #2: Clean master MP4 (BGM voice-ducking + EBU R128 loudnorm + MP4 chapters)
        clean_mp4 = exports_dir / f"{slug}_clean.mp4"
        tmp_clean = make_sibling_tmp_path(clean_mp4, suffix=".mp4")
        has_bgm = bgm_path is not None and Path(bgm_path).exists()
        loud_str = f"loudnorm=I={loud_i}:TP={loud_tp}:LRA={loud_lra}"

        try:
            if has_bgm:
                bgm_vol = max(0.02, min(0.6, float(bgm_volume)))
                # Use -stream_loop -1 + uniform fltp/48kHz/stereo normalization before sidechaincompress
                duck_filter = (
                    f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={bgm_vol:.3f}[bgm];"
                    f"[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asplit=2[voice][voice_sc];"
                    f"[bgm][voice_sc]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=250[bgm_duck];"
                    f"[voice][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2"
                    + (f",{loud_str}[aout]" if enable_loudnorm else "[aout]")
                )
                _run_ffmpeg(
                    [
                        "-i",
                        str(merged_raw),
                        "-stream_loop",
                        "-1",
                        "-i",
                        str(bgm_path),
                        "-i",
                        str(meta_file),
                        "-filter_complex",
                        duck_filter,
                        "-map",
                        "0:v:0",
                        "-map",
                        "[aout]",
                        "-map_metadata",
                        "2",
                        "-c:v",
                        "copy",
                        "-c:a",
                        "aac",
                        "-ar",
                        "48000",
                        "-ac",
                        "2",
                        "-b:a",
                        "192k",
                        "-shortest",
                        "-movflags",
                        "+faststart",
                        str(tmp_clean),
                    ]
                )
            elif enable_loudnorm:
                try:
                    _run_ffmpeg(
                        [
                            "-i",
                            str(merged_raw),
                            "-i",
                            str(meta_file),
                            "-map",
                            "0:v:0",
                            "-map",
                            "0:a:0",
                            "-map_metadata",
                            "1",
                            "-c:v",
                            "copy",
                            "-af",
                            loud_str,
                            "-c:a",
                            "aac",
                            "-ar",
                            "48000",
                            "-ac",
                            "2",
                            "-b:a",
                            "192k",
                            "-movflags",
                            "+faststart",
                            str(tmp_clean),
                        ]
                    )
                except RuntimeError as exc:
                    # Pure digital silence (e.g. motion-card-only project without BGM) can trigger
                    # NaN/+-Inf inside FFmpeg single-pass loudnorm; fall back cleanly to AAC copy.
                    if "NaN" not in str(exc) and "Inf" not in str(exc):
                        raise
                    logger.warning("loudnorm skipped on pure-silence track; falling back to direct AAC copy.")
                    _run_ffmpeg(
                        [
                            "-i",
                            str(merged_raw),
                            "-i",
                            str(meta_file),
                            "-map",
                            "0:v:0",
                            "-map",
                            "0:a:0",
                            "-map_metadata",
                            "1",
                            "-c:v",
                            "copy",
                            "-c:a",
                            "aac",
                            "-ar",
                            "48000",
                            "-ac",
                            "2",
                            "-b:a",
                            "192k",
                            "-movflags",
                            "+faststart",
                            str(tmp_clean),
                        ]
                    )
            else:
                _run_ffmpeg(
                    [
                        "-i",
                        str(merged_raw),
                        "-i",
                        str(meta_file),
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0",
                        "-map_metadata",
                        "1",
                        "-c",
                        "copy",
                        "-movflags",
                        "+faststart",
                        str(tmp_clean),
                    ]
                )
            os.replace(tmp_clean, clean_mp4)
        except BaseException:
            tmp_clean.unlink(missing_ok=True)
            raise

        # 4. Deliverable #1: Subtitled direct-publish MP4 (ASS if libass available, else batched Pillow PNG overlay)
        subtitled_mp4 = exports_dir / f"{slug}_subtitled.mp4"
        subtitles_burned = False
        if burn_subtitles and subtitle_segments:
            if _ffmpeg_has_filter("ass"):
                tmp_sub = make_sibling_tmp_path(subtitled_mp4, suffix=".mp4")
                ass_escaped = _escape_ffmpeg_filter_path(ass_path)
                try:
                    _run_ffmpeg(
                        [
                            "-i",
                            str(clean_mp4),
                            "-i",
                            str(meta_file),
                            "-map",
                            "0:v:0",
                            "-map",
                            "0:a:0",
                            "-map_metadata",
                            "1",
                            "-vf",
                            f"ass='{ass_escaped}'",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "veryfast",
                            "-crf",
                            crf,
                            "-pix_fmt",
                            "yuv420p",
                            "-c:a",
                            "copy",
                            "-movflags",
                            "+faststart",
                            str(tmp_sub),
                        ]
                    )
                    os.replace(tmp_sub, subtitled_mp4)
                except BaseException:
                    tmp_sub.unlink(missing_ok=True)
                    raise
                subtitles_burned = True
            else:
                _burn_subtitles_via_png_overlay(
                    clean_mp4=clean_mp4,
                    meta_file=meta_file,
                    segments=subtitle_segments,
                    output_mp4=subtitled_mp4,
                    work_dir=exports_dir,
                    width=width,
                    height=height,
                    is_vertical=is_vertical,
                    crf=crf,
                )
                subtitles_burned = True
        else:
            atomic_copy_file(clean_mp4, subtitled_mp4)

        # 5. Deliverable #3: Per-chapter standalone export pack
        exported_chapters: list[dict[str, Any]] = []
        if export_chapter_packs:
            chapter_packs_dir.mkdir(parents=True, exist_ok=True)
            for ch_mp4, bm in zip(chapter_outputs, chapter_bookmarks):
                dest_ch = chapter_packs_dir / f"{slug}_{bm['chapter_id']}.mp4"
                atomic_copy_file(ch_mp4, dest_ch)
                exported_chapters.append(
                    {
                        "chapter_id": bm["chapter_id"],
                        "title": bm["title"],
                        "path": str(dest_ch),
                        "duration": round(bm["end"] - bm["start"], 3),
                    }
                )

        # 6. Auto-generate HD Cover Image (cover.jpg)
        cover_jpg = exports_dir / f"{slug}_cover.jpg"
        try:
            extract_video_frame(subtitled_mp4, cover_jpg)
        except Exception as exc:
            logger.warning("Cover extraction skipped: %s", exc)
            cover_jpg = None  # type: ignore[assignment]
    finally:
        try:
            merged_raw.unlink(missing_ok=True)
        except OSError:
            pass

    final_probe = probe_media(subtitled_mp4)
    return {
        "platform_preset": preset_id,
        "subtitled_mp4": str(subtitled_mp4),
        "clean_mp4": str(clean_mp4),
        "srt_path": str(srt_path),
        "vtt_path": str(vtt_path),
        "ass_path": str(ass_path),
        "cover_jpg": str(cover_jpg) if cover_jpg and Path(cover_jpg).exists() else None,
        "subtitles_burned": subtitles_burned,
        "subtitle_count": len(subtitle_segments),
        "chapter_pack": exported_chapters,
        "chapters_reused": reused_chapters,
        "chapters_rebuilt": rebuilt_chapters,
        "probe": final_probe,
    }


def compose_animatic_preview(
    *,
    project: dict[str, Any],
    project_dir: Path,
    bgm_path: Path | None = None,
    bgm_volume: float = 0.14,
    fps: int = 24,
    resolution: str = "720p",
) -> dict[str, Any]:
    """Build a $0.00 cost full-film Animatic preview from pure-code storyboard cards + uploaded anchors + subtitles."""
    pdir = Path(project_dir)
    anim_dir = pdir / "exports" / "_animatic_clips"
    exports_dir = pdir / "exports"
    anim_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)

    aspect_ratio = str(project.get("aspect_ratio") or "16:9")
    width, height = resolve_dimensions(aspect_ratio, resolution)
    slug = str(project.get("slug") or project.get("project_id") or "avt_video")
    anchors_by_id = {a["anchor_id"]: a for a in project.get("anchors") or []}

    clip_paths: list[Path] = []
    subtitle_segments: list[SubtitleSegment] = []
    cursor = 0.0
    shots_rendered = 0

    for ch in project.get("chapters") or []:
        for sh in ch.get("shots") or []:
            dur = max(1.0, float(sh.get("duration") or 4.0))
            sid = str(sh.get("shot_id") or f"s{shots_rendered + 1:02d}")
            clip_out = anim_dir / f"{sid}_animatic.mp4"

            # Reuse already-rendered video take if one exists; otherwise synthesize $0 card
            existing_vp = _resolve_active_shot_video(sh)
            if existing_vp and Path(existing_vp).exists():
                normalize_clip(
                    Path(existing_vp),
                    clip_out,
                    width=width,
                    height=height,
                    fps=fps,
                    external_audio_path=Path(sh["external_audio_path"]) if sh.get("external_audio_path") else None,
                )
            elif sh.get("kind") == "motion_card":
                pay = dict(sh.get("motion_payload") or {})
                pay.setdefault("title", sh.get("title") or "")
                if not pay.get("image_path") and sh.get("anchor_ids"):
                    anc = anchors_by_id.get(sh["anchor_ids"][0])
                    if anc and anc.get("local_path"):
                        pay["image_path"] = anc["local_path"]
                render_motion_card(
                    template=str(sh.get("motion_template") or "formula_steps"),
                    payload=pay,
                    output_path=clip_out,
                    duration=dur,
                    aspect_ratio=aspect_ratio,
                    resolution=resolution,
                    fps=fps,
                )
            else:
                img_path = None
                for aid in sh.get("anchor_ids") or []:
                    anc = anchors_by_id.get(aid)
                    if anc and anc.get("asset_type", "image") == "image" and anc.get("local_path") and Path(anc["local_path"]).exists():
                        img_path = anc["local_path"]
                        break
                cam_note = " · ".join(x for x in [str(sh.get("camera") or ""), str(sh.get("lighting") or "")] if x)
                pay = {
                    "shot_badge": f"#{int(sh.get('index') or shots_rendered + 1):02d} · ANIMATIC $0 预演",
                    "title": str(sh.get("title") or sid),
                    "meta": f"{sh.get('model') or 'seedance-2.5'} · {sh.get('mode') or 't2v'} · {dur:.1f}s",
                    "action_prompt": str(sh.get("action_prompt") or ""),
                    "camera_note": cam_note,
                    "dialogue": str(sh.get("dialogue") or ""),
                    "image_path": img_path,
                    "show_inline_dialogue": False,
                }
                render_motion_card(
                    template="animatic_card",
                    payload=pay,
                    output_path=clip_out,
                    duration=dur,
                    aspect_ratio=aspect_ratio,
                    resolution=resolution,
                    fps=fps,
                )

            actual_dur = probe_media(clip_out)["duration"]
            dialogue = str(sh.get("dialogue") or "").strip()
            if dialogue:
                subtitle_segments.append(
                    SubtitleSegment(start=cursor + 0.08, end=max(cursor + 0.4, cursor + actual_dur - 0.08), text=dialogue)
                )
            cursor += actual_dur
            clip_paths.append(clip_out)
            shots_rendered += 1

    if not clip_paths:
        raise ValueError("工程分镜为空，无法生成 $0 预演片。请先通过 avt_create_project 创建至少一个镜头。")

    is_vertical = height > width or aspect_ratio == "9:16"
    paged_subs = paginate_subtitle_segments(subtitle_segments, is_vertical=is_vertical)
    srt_path = generate_srt(paged_subs, exports_dir / f"{slug}_animatic.srt")
    vtt_path = generate_vtt(paged_subs, exports_dir / f"{slug}_animatic.vtt")
    ass_path = generate_ass(paged_subs, exports_dir / f"{slug}_animatic.ass", width=width, height=height, aspect_ratio=aspect_ratio)
    meta_file = _build_chapters_metadata_file(
        [{"chapter_id": "animatic", "title": "Animatic Preview", "start": 0.0, "end": cursor}],
        exports_dir / "animatic_meta.txt",
    )

    animatic_mp4 = exports_dir / f"{slug}_animatic.mp4"
    raw_anim = make_sibling_tmp_path(animatic_mp4, suffix=".mp4")
    bgm_anim = make_sibling_tmp_path(animatic_mp4, suffix=".mp4")
    try:
        if len(clip_paths) == 1:
            atomic_copy_file(clip_paths[0], raw_anim)
        else:
            clist = _write_concat_list(clip_paths, anim_dir / "animatic_concat.txt")
            _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(clist), "-c", "copy", "-movflags", "+faststart", str(raw_anim)])

        src_for_subs = raw_anim
        if bgm_path and Path(bgm_path).exists():
            bgm_vol = max(0.02, min(0.6, float(bgm_volume)))
            _run_ffmpeg(
                [
                    "-i",
                    str(raw_anim),
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(bgm_path),
                    "-filter_complex",
                    f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={bgm_vol:.3f}[bgm];"
                    f"[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[v0];"
                    f"[v0][bgm]amix=inputs=2:duration=first[aout]",
                    "-map",
                    "0:v:0",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-b:a",
                    "160k",
                    "-shortest",
                    str(bgm_anim),
                ]
            )
            src_for_subs = bgm_anim

        if paged_subs:
            if _ffmpeg_has_filter("ass"):
                tmp_final = make_sibling_tmp_path(animatic_mp4, suffix=".mp4")
                ass_esc = _escape_ffmpeg_filter_path(ass_path)
                try:
                    _run_ffmpeg(
                        [
                            "-i",
                            str(src_for_subs),
                            "-vf",
                            f"ass='{ass_esc}'",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "veryfast",
                            "-crf",
                            "22",
                            "-pix_fmt",
                            "yuv420p",
                            "-c:a",
                            "copy",
                            "-movflags",
                            "+faststart",
                            str(tmp_final),
                        ]
                    )
                    os.replace(tmp_final, animatic_mp4)
                except BaseException:
                    tmp_final.unlink(missing_ok=True)
                    raise
            else:
                _burn_subtitles_via_png_overlay(
                    clean_mp4=src_for_subs,
                    meta_file=meta_file,
                    segments=paged_subs,
                    output_mp4=animatic_mp4,
                    work_dir=exports_dir,
                    width=width,
                    height=height,
                    is_vertical=is_vertical,
                    crf="22",
                )
        else:
            atomic_copy_file(src_for_subs, animatic_mp4)
    finally:
        raw_anim.unlink(missing_ok=True)
        bgm_anim.unlink(missing_ok=True)
        shutil.rmtree(anim_dir, ignore_errors=True)

    probe = probe_media(animatic_mp4)
    return {
        "animatic_mp4": str(animatic_mp4),
        "srt_path": str(srt_path),
        "vtt_path": str(vtt_path),
        "shots_rendered": shots_rendered,
        "duration": probe["duration"],
        "cost": 0.0,
        "probe": probe,
    }


def _resolve_active_shot_video(shot: dict[str, Any]) -> str | None:
    takes = shot.get("takes") or []
    idx = shot.get("active_take_index", -1)
    if takes and 0 <= idx < len(takes):
        return takes[idx].get("local_video_path")
    if takes:
        return takes[-1].get("local_video_path")
    return shot.get("local_video_path")
