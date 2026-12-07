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
    detect_cjk_font_family, load_font, render_motion_card,
    resolve_dimensions, resolve_ffmpeg_bin, wrap_text,
)

logger = logging.getLogger("avt.composer")

_PRESET_ROWS = (
    ("douyin_9x16", "抖音 / 小红书 / Reels (9:16 竖屏)", "9:16", "1080p", 1080, 1920, 30, "19", "10M", "16M", -14.0, -1.5, 9.0, "douyin_9x16"),
    ("bilibili_16x9", "B站 / YouTube / 精品网课 (16:9 横屏)", "16:9", "1080p", 1920, 1080, 30, "18", "12M", "20M", -16.0, -1.5, 11.0, "subtitle_16x9"),
    ("cinema_21x9", "宽银幕电影 / 游戏 CG (21:9 影院)", "21:9", "1080p", 2520, 1080, 24, "17", "18M", "28M", -16.0, -1.5, 11.0, "cinema_21x9"),
    ("square_1x1", "信息流 / 社群 / 电商主图 (1:1 方屏)", "1:1", "1080p", 1080, 1080, 30, "19", "8M", "14M", -15.0, -1.5, 10.0, "square_1x1"),
)
_PRESET_KEYS = ("id", "label", "aspect_ratio", "resolution", "width", "height", "fps", "crf", "maxrate", "bufsize", "loudnorm_i", "loudnorm_tp", "loudnorm_lra", "safe_zone")
PLATFORM_PRESETS: dict[str, dict[str, Any]] = {row[0]: dict(zip(_PRESET_KEYS, row)) for row in _PRESET_ROWS}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;，,])\s*")
_AF_FMT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
_AF_STEREO_48K = f"aresample=48000:async=1,{_AF_FMT},apad"
_AENC_160K = ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k"]
_AENC_192K = ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]


@dataclass
class SubtitleSegment:
    start: float
    end: float
    text: str


def probe_media(path: Path) -> dict[str, Any]:
    """Run ffprobe and return structured video/audio stream metadata."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Media file not found for ffprobe: {p}")
    proc = subprocess.run([resolve_ffmpeg_bin("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters", str(p)], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {p.name}: {(proc.stderr or '')[-400:]}")
    info = json.loads(proc.stdout or "{}")
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    fmt, fps = info.get("format") or {}, 0.0
    if v:
        rate_str = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            fps = round(float(num) / float(den), 3) if float(den) > 0 else 0.0
        else:
            fps = float(rate_str)
    dur = float(fmt.get("duration") or (v or {}).get("duration") or (a or {}).get("duration") or 0.0)
    return {
        "path": str(p), "duration": round(dur, 3), "size_bytes": int(fmt.get("size") or p.stat().st_size),
        "width": int(v.get("width", 0)) if v else 0, "height": int(v.get("height", 0)) if v else 0,
        "fps": fps, "video_codec": v.get("codec_name") if v else None, "pix_fmt": v.get("pix_fmt") if v else None,
        "has_audio": a is not None, "audio_codec": a.get("codec_name") if a else None,
        "sample_rate": int(a.get("sample_rate", 0)) if a else 0, "channels": int(a.get("channels", 0)) if a else 0,
        "chapters": info.get("chapters") or [],
    }


def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run([resolve_ffmpeg_bin("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg command failed (exit {proc.returncode}): {(proc.stderr or proc.stdout or '').strip()[-800:]}")


def _ffmpeg_atomic(dest: Path, build_args: Any, *, suffix: str | None = ".mp4") -> Path:
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = make_sibling_tmp_path(dest_p, suffix=suffix)
    try:
        _run_ffmpeg(build_args(tmp_out) if callable(build_args) else [*build_args, str(tmp_out)])
        os.replace(tmp_out, dest_p)
        return dest_p
    except BaseException:
        tmp_out.unlink(missing_ok=True)
        raise


@functools.lru_cache(maxsize=8)
def _ffmpeg_filters_output(ffmpeg_bin: str) -> str:
    return subprocess.run([ffmpeg_bin, "-hide_banner", "-filters"], capture_output=True, text=True, check=True).stdout


def _ffmpeg_has_filter(filter_name: str) -> bool:
    try:
        return f" {filter_name} " in _ffmpeg_filters_output(resolve_ffmpeg_bin("ffmpeg"))
    except Exception:
        return False


def _display_units(text: str) -> float:
    return sum(0.55 if ord(ch) < 128 else 1.0 for ch in text)


def paginate_subtitle_segments(segments: list[SubtitleSegment], *, is_vertical: bool = False) -> list[SubtitleSegment]:
    """Split long subtitle lines into readable timed pages in O(L) time."""
    max_units, out = (24.0 if is_vertical else 38.0), []
    for seg in segments:
        txt = re.sub(r"\s+", " ", (seg.text or "").strip())
        if not txt:
            continue
        if (seg.end - seg.start) < 1.2 or _display_units(txt) <= max_units:
            out.append(SubtitleSegment(start=seg.start, end=seg.end, text=txt))
            continue
        pages, buf, buf_u = [], "", 0.0
        for cl in (c.strip() for c in _SENTENCE_SPLIT_RE.split(txt) if c.strip()):
            cl_u = _display_units(cl)
            if cl_u > max_units:
                if buf:
                    pages.append(buf.strip())
                    buf, buf_u = "", 0.0
                sub_chars, sub_u = [], 0.0
                for ch in cl:
                    ch_u = 0.55 if ord(ch) < 128 else 1.0
                    if sub_u + ch_u > max_units and sub_chars:
                        pages.append("".join(sub_chars).strip())
                        sub_chars, sub_u = [ch], ch_u
                    else:
                        sub_chars.append(ch)
                        sub_u += ch_u
                if sub_chars:
                    buf, buf_u = "".join(sub_chars), sub_u
                continue
            needs_sp = bool(buf and buf[-1].isascii() and cl[0].isascii())
            cand_u = buf_u + (0.55 if needs_sp else 0.0) + cl_u
            if cand_u <= max_units:
                buf, buf_u = (f"{buf} {cl}".strip() if needs_sp else f"{buf}{cl}"), cand_u
            else:
                if buf:
                    pages.append(buf.strip())
                buf, buf_u = cl, cl_u
        if buf:
            pages.append(buf.strip())
        if len(pages) <= 1:
            out.append(SubtitleSegment(start=seg.start, end=seg.end, text=txt))
            continue
        page_units = [max(1.0, _display_units(p)) for p in pages]
        total_u, span, t_cur, last_i = sum(page_units), max(0.4, seg.end - seg.start), seg.start, len(pages) - 1
        for i, (page, pu) in enumerate(zip(pages, page_units)):
            t_next = seg.end if i == last_i else min(seg.end, t_cur + span * (pu / total_u))
            out.append(SubtitleSegment(start=round(t_cur, 3), end=round(max(t_cur + 0.25, t_next), 3), text=page))
            t_cur = t_next
    return out


def _format_ms_ts(seconds: float, sep: str) -> str:
    h, rem = divmod(max(0, int(round(seconds * 1000))), 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _format_srt_time(seconds: float) -> str:
    return _format_ms_ts(seconds, ",")


def _format_vtt_time(seconds: float) -> str:
    return _format_ms_ts(seconds, ".")


def _format_ass_time(seconds: float) -> str:
    h, rem = divmod(max(0, int(round(seconds * 100))), 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _write_cue_file(segments: list[SubtitleSegment], output_path: Path, fmt_fn: Any, header: list[str] | None = None) -> Path:
    blocks, idx = list(header or []), 1
    for seg in segments:
        if txt := (seg.text or "").strip():
            blocks.append(f"{idx}\n{fmt_fn(seg.start)} --> {fmt_fn(seg.end)}\n{txt}\n")
            idx += 1
    return atomic_write_text(Path(output_path), "\n".join(blocks))


def generate_srt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    return _write_cue_file(segments, output_path, _format_srt_time)


def generate_vtt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    return _write_cue_file(segments, output_path, _format_vtt_time, header=["WEBVTT\n"])


def generate_ass(
    segments: list[SubtitleSegment], output_path: Path, *, width: int = 1920, height: int = 1080, aspect_ratio: str = "16:9", font_name: str | None = None,
) -> Path:
    eff_font, is_v = font_name or detect_cjk_font_family() or "PingFang SC", height > width or aspect_ratio == "9:16"
    fsize = max(36, int(width * 0.048)) if is_v else max(32, int(height * 0.048))
    ml, mr, mv = (int(width * 0.06), int(width * 0.14), int(height * 0.22)) if is_v else (int(width * 0.08), int(width * 0.08), int(height * 0.055))
    header = (
        f"[Script Info]\nTitle: Antigravity Video Studio Subtitles\nScriptType: v4.00+\nWrapStyle: 2\n"
        f"ScaledBorderAndShadow: yes\nPlayResX: {width}\nPlayResY: {height}\n\n[V4+ Styles]\n"
        f"Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{eff_font},{fsize},&H00FFFFFF,&H0000D7FF,&H00101218,&H90000000,-1,0,0,0,100,100,1,0,1,3.2,1.5,2,{ml},{mr},{mv},1\n\n"
        f"[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = [f"Dialogue: 0,{_format_ass_time(s.start)},{_format_ass_time(s.end)},Default,,0,0,0,,{_escape_ass_text(t)}" for s in segments if (t := (s.text or "").strip())]
    return atomic_write_text(Path(output_path), header + "\n".join(events) + "\n")


def _write_subtitle_bundle(subs: list[SubtitleSegment], out_dir: Path, stem: str, width: int, height: int, ar: str) -> tuple[Path, Path, Path]:
    return (
        generate_srt(subs, out_dir / f"{stem}.srt"),
        generate_vtt(subs, out_dir / f"{stem}.vtt"),
        generate_ass(subs, out_dir / f"{stem}.ass", width=width, height=height, aspect_ratio=ar),
    )


def extract_video_frame(video_path: Path, output_path: Path, *, timestamp: float | None = None, quality: int = 2) -> Path:
    src, dest = Path(video_path), Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.0, float(probe_media(src).get("duration") or 0.0))
    ts = (min(max(0.0, dur * 0.2), max(0.0, dur - 0.1)) if dur > 0.2 else 0.0) if timestamp is None else (max(0.0, min(float(timestamp), max(0.0, dur - 0.05))) if dur > 0.05 else 0.0)
    q, tmp_out = str(max(1, min(31, int(quality)))), make_sibling_tmp_path(dest)
    try:
        _run_ffmpeg(["-ss", f"{ts:.3f}", "-i", str(src), "-frames:v", "1", "-q:v", q, str(tmp_out)])
        if not tmp_out.exists() or tmp_out.stat().st_size == 0:
            _run_ffmpeg(["-i", str(src), "-frames:v", "1", "-q:v", q, str(tmp_out)])
        os.replace(tmp_out, dest)
        return dest
    except BaseException:
        tmp_out.unlink(missing_ok=True)
        raise


def extract_last_frame(video_path: Path, output_path: Path) -> Path:
    dur = max(0.0, float(probe_media(Path(video_path)).get("duration") or 0.0))
    return extract_video_frame(Path(video_path), Path(output_path), timestamp=max(0.0, dur - 0.08), quality=2)


def normalize_clip(
    input_path: Path, output_path: Path, *, width: int, height: int, fps: int = 30,
    external_audio_path: Path | None = None, crf: str = "19", maxrate: str | None = None, bufsize: str | None = None,
) -> Path:
    """Normalize arbitrary VFR/heterogeneous clip to uniform resolution, SAR=1, CFR fps, timescale=90000 & 48kHz stereo."""
    src, meta = Path(input_path), probe_media(Path(input_path))
    clip_dur = max(0.1, float(meta.get("duration") or 0.0))
    vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps},format=yuv420p"
    v_enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-video_track_timescale", "90000", *(["-maxrate", maxrate, "-bufsize", bufsize or maxrate] if maxrate else [])]
    if external_audio_path and Path(external_audio_path).exists():
        ext_a = Path(external_audio_path)
        target_dur = max(clip_dur, float(probe_media(ext_a).get("duration") or 0.0))
        if (pad_extra := max(0.0, target_dur - clip_dur)) > 0.05:
            vf = f"{vf},tpad=stop_mode=clone:stop_duration={pad_extra:.3f}"
        args = ["-i", str(src), "-i", str(ext_a), "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-af", _AF_STEREO_48K, "-t", f"{target_dur:.3f}", *v_enc, *_AENC_160K]
    elif meta["has_audio"]:
        args = ["-i", str(src), "-map", "0:v:0", "-map", "0:a:0", "-vf", vf, "-af", _AF_STEREO_48K, "-t", f"{clip_dur:.3f}", *v_enc, *_AENC_160K]
    else:
        args = ["-i", str(src), "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-t", f"{clip_dur:.3f}", *v_enc, *_AENC_160K, "-shortest"]
    return _ffmpeg_atomic(output_path, args)


def _chapter_signature(chapter_clips: list[dict[str, Any]], width: int, height: int, fps: int, preset_id: str = "") -> str:
    h = hashlib.sha256(f"{width}x{height}@{fps}:{preset_id}".encode("utf-8"))
    for item in chapter_clips:
        p = Path(item["video_path"])
        st = p.stat()
        h.update(f"{item['shot_id']}:{p}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
        if (ext := item.get("external_audio_path")) and Path(ext).exists():
            est = Path(ext).stat()
            h.update(f"aud:{ext}:{est.st_size}:{est.st_mtime_ns}".encode("utf-8"))
    return h.hexdigest()


def _write_concat_list(paths: list[Path], list_path: Path) -> Path:
    lines = [f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in paths]
    return atomic_write_text(list_path, "\n".join(lines) + "\n")


def _build_chapters_metadata_file(chapters_info: list[dict[str, Any]], meta_path: Path) -> Path:
    lines = [";FFMETADATA1"]
    for ch in chapters_info:
        title = str(ch["title"]).replace("=", r"\=").replace(";", r"\;").replace("#", r"\#").replace("\n", " ")
        lines.extend(["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={int(round(ch['start'] * 1000))}", f"END={int(round(ch['end'] * 1000))}", f"title={title}"])
    return atomic_write_text(meta_path, "\n".join(lines) + "\n")


def _render_subtitle_png(text: str, dest: Path, *, video_width: int, video_height: int, is_vertical: bool) -> Path:
    fsize = max(32, int(video_width * 0.044)) if is_vertical else max(30, int(video_height * 0.044))
    font, dummy = load_font(fsize, bold=True), ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines = wrap_text(dummy, text.strip(), font, int(video_width * (0.76 if is_vertical else 0.84)))[:3]
    sizes = [dummy.textbbox((0, 0), ln, font=font) for ln in lines]
    tw, lh = max((b[2] - b[0] for b in sizes), default=100), max((b[3] - b[1] for b in sizes), default=fsize) + 10
    bw, bh = min(video_width - 24, tw + 52), lh * len(lines) + 28
    img = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=14, fill=(9, 11, 16, 196), outline=(255, 255, 255, 48), width=2)
    y = 14
    for ln, b in zip(lines, sizes):
        draw.text(((bw - (b[2] - b[0])) // 2, y), ln, font=font, fill=(255, 255, 255, 255), stroke_width=3, stroke_fill=(12, 15, 22, 240))
        y += lh
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, format="PNG")
    return dest


def _burn_subtitles_via_png_overlay(
    *, clean_mp4: Path, meta_file: Path, segments: list[SubtitleSegment], output_mp4: Path,
    work_dir: Path, width: int, height: int, is_vertical: bool, crf: str = "19",
) -> None:
    sub_dir, valid = work_dir / "_sub_pngs", [s for s in segments if (s.text or "").strip()]
    if not valid:
        atomic_copy_file(clean_mp4, output_mp4)
        return
    sub_dir.mkdir(parents=True, exist_ok=True)
    y_expr = f"H-h-{int(height * 0.22)}" if is_vertical else f"H-h-{int(height * 0.055)}"
    x_expr = f"(W-w)/2-{int(width * 0.04)}" if is_vertical else "(W-w)/2"
    cur_src, temps = clean_mp4, []
    try:
        for bi in range(0, len(valid), 24):
            batch, is_last = valid[bi : bi + 24], (bi + 24) >= len(valid)
            target_out = make_sibling_tmp_path(output_mp4, suffix=".mp4")
            if not is_last:
                temps.append(target_out)
            in_args, fparts, cur_lbl = ["-i", str(cur_src), "-i", str(meta_file)], [], "[0:v]"
            for idx, seg in enumerate(batch):
                in_args.extend(["-i", str(_render_subtitle_png(seg.text, sub_dir / f"sub_{bi + idx:04d}.png", video_width=width, video_height=height, is_vertical=is_vertical))])
                nxt = "[vout]" if idx == len(batch) - 1 else f"[v{idx}]"
                fparts.append(f"{cur_lbl}[{idx + 2}:v]overlay=x={x_expr}:y={y_expr}:enable='between(t,{seg.start:.3f},{seg.end:.3f})'{nxt}")
                cur_lbl = nxt
            _run_ffmpeg([*in_args, "-filter_complex", ";".join(fparts), "-map", "[vout]", "-map", "0:a:0", "-map_metadata", "1", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(target_out)])
            if is_last:
                os.replace(target_out, output_mp4)
            else:
                cur_src = target_out
    finally:
        shutil.rmtree(sub_dir, ignore_errors=True)
        for tf in temps:
            try:
                tf.unlink(missing_ok=True)
            except OSError:
                pass


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")


def _burn_subtitles_unified(
    *, src_mp4: Path, out_mp4: Path, ass_path: Path, meta_file: Path, segments: list[SubtitleSegment],
    work_dir: Path, width: int, height: int, is_vertical: bool, crf: str, include_meta: bool,
) -> bool:
    if not segments:
        atomic_copy_file(src_mp4, out_mp4)
        return False
    if _ffmpeg_has_filter("ass"):
        in_args = ["-i", str(src_mp4), "-i", str(meta_file), "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "1"] if include_meta else ["-i", str(src_mp4)]
        _ffmpeg_atomic(out_mp4, [*in_args, "-vf", f"ass='{_escape_ffmpeg_filter_path(ass_path)}'", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart"])
    else:
        _burn_subtitles_via_png_overlay(clean_mp4=src_mp4, meta_file=meta_file, segments=segments, output_mp4=out_mp4, work_dir=work_dir, width=width, height=height, is_vertical=is_vertical, crf=crf)
    return True


def _concat_mp4s(paths: list[Path], out_mp4: Path, list_path: Path) -> None:
    if len(paths) == 1:
        atomic_copy_file(paths[0], out_mp4)
    else:
        _ffmpeg_atomic(out_mp4, ["-f", "concat", "-safe", "0", "-i", str(_write_concat_list(paths, list_path)), "-c", "copy", "-movflags", "+faststart"])


def compose_project_video(
    *, project: dict[str, Any], project_dir: Path, fps: int = 30, bgm_path: Path | None = None,
    bgm_volume: float = 0.14, enable_loudnorm: bool = True, burn_subtitles: bool = True,
    export_chapter_packs: bool = True, platform_preset: str | None = None,
) -> dict[str, Any]:
    """Master a multi-chapter project with incremental chapter caching, loudnorm, BGM ducking, subtitles & cover."""
    pdir = Path(project_dir)
    chapters_dir, norm_dir, exports_dir = pdir / "chapters", pdir / "chapters" / "_norm", pdir / "exports"
    chapter_packs_dir = exports_dir / "chapters_pack"
    for d in (chapters_dir, norm_dir, exports_dir):
        d.mkdir(parents=True, exist_ok=True)

    if preset := PLATFORM_PRESETS.get(str(platform_preset or "").strip().lower()):
        ar, width, height, eff_fps, crf = preset["aspect_ratio"], int(preset["width"]), int(preset["height"]), int(preset["fps"]), str(preset["crf"])
        maxrate, bufsize, loud_i, loud_tp, loud_lra, preset_id = preset.get("maxrate"), preset.get("bufsize"), float(preset["loudnorm_i"]), float(preset["loudnorm_tp"]), float(preset["loudnorm_lra"]), preset["id"]
    else:
        ar = str(project.get("aspect_ratio") or "16:9")
        width, height = resolve_dimensions(ar, str(project.get("resolution") or "1080p"))
        eff_fps, crf, maxrate, bufsize, loud_i, loud_tp, loud_lra, preset_id = max(15, int(fps)), "19", None, None, -16.0, -1.5, 11.0, "custom"

    slug, is_v = str(project.get("slug") or project.get("project_id") or "avt_video"), height > width or ar == "9:16"
    chapter_outputs, chapter_bookmarks, raw_subs, reused_ch, rebuilt_ch, cursor = [], [], [], [], [], 0.0

    for ch in project.get("chapters") or []:
        ch_id, ch_title = str(ch["chapter_id"]), str(ch.get("title") or ch["chapter_id"])
        clips_spec = [
            {"shot_id": sh["shot_id"], "video_path": vp, "dialogue": str(sh.get("dialogue") or "").strip(), "external_audio_path": sh.get("external_audio_path")}
            for sh in ch.get("shots") or [] if (vp := _resolve_active_shot_video(sh)) and Path(vp).exists()
        ]
        if not clips_spec:
            continue
        sig, ch_mp4, ch_sig_file = _chapter_signature(clips_spec, width, height, eff_fps, preset_id=preset_id), chapters_dir / f"{ch_id}.mp4", chapters_dir / f"{ch_id}.sig.json"
        cached_durs = None
        if ch_mp4.exists() and ch_sig_file.exists():
            try:
                saved = json.loads(ch_sig_file.read_text(encoding="utf-8"))
                if saved.get("signature") == sig and isinstance(saved.get("shot_durations"), list):
                    cached_durs = [float(x) for x in saved["shot_durations"]]
            except Exception:
                cached_durs = None
        if cached_durs is not None and len(cached_durs) == len(clips_spec):
            reused_ch.append(ch_id)
            shot_durs = cached_durs
        else:
            rebuilt_ch.append(ch_id)
            norm_paths, shot_durs = [], []
            for item in clips_spec:
                nout = norm_dir / f"{ch_id}_{item['shot_id']}.mp4"
                normalize_clip(Path(item["video_path"]), nout, width=width, height=height, fps=eff_fps, external_audio_path=Path(item["external_audio_path"]) if item.get("external_audio_path") else None, crf=crf, maxrate=maxrate, bufsize=bufsize)
                norm_paths.append(nout)
                shot_durs.append(probe_media(nout)["duration"])
            _concat_mp4s(norm_paths, ch_mp4, chapters_dir / f"{ch_id}_concat.txt")
            atomic_write_json(ch_sig_file, {"signature": sig, "shot_durations": shot_durs})

        ch_start = cursor
        for item, dur in zip(clips_spec, shot_durs):
            if item["dialogue"]:
                raw_subs.append(SubtitleSegment(start=cursor + 0.08, end=max(cursor + 0.4, cursor + dur - 0.08), text=item["dialogue"]))
            cursor += dur
        chapter_bookmarks.append({"chapter_id": ch_id, "title": ch_title, "start": ch_start, "end": cursor})
        chapter_outputs.append(ch_mp4)

    if not chapter_outputs:
        raise ValueError("工程中尚无已就绪的视频片段可供合成，请先运行镜头生成、纯代码动效渲染或 $0 预演。")

    subs = paginate_subtitle_segments(raw_subs, is_vertical=is_v)
    merged_raw = make_sibling_tmp_path(exports_dir / f"{slug}_merged_raw.mp4", suffix=".mp4")
    try:
        _concat_mp4s(chapter_outputs, merged_raw, exports_dir / "master_concat.txt")
        meta_file = _build_chapters_metadata_file(chapter_bookmarks, exports_dir / "chapters_meta.txt")
        srt_path, vtt_path, ass_path = _write_subtitle_bundle(subs, exports_dir, slug, width, height, ar)

        clean_mp4, loud_str = exports_dir / f"{slug}_clean.mp4", f"loudnorm=I={loud_i}:TP={loud_tp}:LRA={loud_lra}"
        if bgm_path is not None and Path(bgm_path).exists():
            bgm_vol = max(0.02, min(0.6, float(bgm_volume)))
            duck_f = (
                f"[1:a]{_AF_FMT},volume={bgm_vol:.3f}[bgm];[0:a]{_AF_FMT},asplit=2[voice][voice_sc];"
                f"[bgm][voice_sc]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=250[bgm_duck];"
                f"[voice][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2" + (f",{loud_str}[aout]" if enable_loudnorm else "[aout]")
            )
            _ffmpeg_atomic(clean_mp4, ["-i", str(merged_raw), "-stream_loop", "-1", "-i", str(bgm_path), "-i", str(meta_file), "-filter_complex", duck_f, "-map", "0:v:0", "-map", "[aout]", "-map_metadata", "2", "-c:v", "copy", *_AENC_192K, "-shortest", "-movflags", "+faststart"])
        elif enable_loudnorm:
            base_in = ["-i", str(merged_raw), "-i", str(meta_file), "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "1", "-c:v", "copy"]
            try:
                _ffmpeg_atomic(clean_mp4, [*base_in, "-af", loud_str, *_AENC_192K, "-movflags", "+faststart"])
            except RuntimeError as exc:
                if "NaN" not in str(exc) and "Inf" not in str(exc):
                    raise
                logger.warning("loudnorm skipped on pure-silence track; falling back to direct AAC copy.")
                _ffmpeg_atomic(clean_mp4, [*base_in, *_AENC_192K, "-movflags", "+faststart"])
        else:
            _ffmpeg_atomic(clean_mp4, ["-i", str(merged_raw), "-i", str(meta_file), "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "1", "-c", "copy", "-movflags", "+faststart"])

        subtitled_mp4 = exports_dir / f"{slug}_subtitled.mp4"
        subtitles_burned = _burn_subtitles_unified(src_mp4=clean_mp4, out_mp4=subtitled_mp4, ass_path=ass_path, meta_file=meta_file, segments=subs if burn_subtitles else [], work_dir=exports_dir, width=width, height=height, is_vertical=is_v, crf=crf, include_meta=True)
        exported_chapters: list[dict[str, Any]] = []
        if export_chapter_packs:
            chapter_packs_dir.mkdir(parents=True, exist_ok=True)
            for ch_mp4, bm in zip(chapter_outputs, chapter_bookmarks):
                dest_ch = chapter_packs_dir / f"{slug}_{bm['chapter_id']}.mp4"
                atomic_copy_file(ch_mp4, dest_ch)
                exported_chapters.append({"chapter_id": bm["chapter_id"], "title": bm["title"], "path": str(dest_ch), "duration": round(bm["end"] - bm["start"], 3)})

        cover_jpg: Path | None = exports_dir / f"{slug}_cover.jpg"
        try:
            extract_video_frame(subtitled_mp4, cover_jpg)
        except Exception as exc:
            logger.warning("Cover extraction skipped: %s", exc)
            cover_jpg = None
    finally:
        try:
            merged_raw.unlink(missing_ok=True)
        except OSError:
            pass

    return {
        "platform_preset": preset_id, "subtitled_mp4": str(subtitled_mp4), "clean_mp4": str(clean_mp4),
        "srt_path": str(srt_path), "vtt_path": str(vtt_path), "ass_path": str(ass_path),
        "cover_jpg": str(cover_jpg) if cover_jpg and cover_jpg.exists() else None,
        "subtitles_burned": subtitles_burned, "subtitle_count": len(subs), "chapter_pack": exported_chapters,
        "chapters_reused": reused_ch, "chapters_rebuilt": rebuilt_ch, "probe": probe_media(subtitled_mp4),
    }


def compose_animatic_preview(
    *, project: dict[str, Any], project_dir: Path, bgm_path: Path | None = None,
    bgm_volume: float = 0.14, fps: int = 24, resolution: str = "720p",
) -> dict[str, Any]:
    """Build a $0.00 cost full-film Animatic preview from pure-code storyboard cards + uploaded anchors + subtitles."""
    pdir = Path(project_dir)
    anim_dir, exports_dir = pdir / "exports" / "_animatic_clips", pdir / "exports"
    anim_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)

    ar = str(project.get("aspect_ratio") or "16:9")
    width, height = resolve_dimensions(ar, resolution)
    slug, anchors_by_id = str(project.get("slug") or project.get("project_id") or "avt_video"), {a["anchor_id"]: a for a in project.get("anchors") or []}
    clip_paths, subs_raw, cursor, shots_rendered = [], [], 0.0, 0

    for ch in project.get("chapters") or []:
        for sh in ch.get("shots") or []:
            dur, sid = max(1.0, float(sh.get("duration") or 4.0)), str(sh.get("shot_id") or f"s{shots_rendered + 1:02d}")
            clip_out = anim_dir / f"{sid}_animatic.mp4"
            if (existing_vp := _resolve_active_shot_video(sh)) and Path(existing_vp).exists():
                normalize_clip(Path(existing_vp), clip_out, width=width, height=height, fps=fps, external_audio_path=Path(sh["external_audio_path"]) if sh.get("external_audio_path") else None)
            elif sh.get("kind") == "motion_card":
                pay = dict(sh.get("motion_payload") or {})
                pay.setdefault("title", sh.get("title") or "")
                if not pay.get("image_path") and sh.get("anchor_ids") and (anc := anchors_by_id.get(sh["anchor_ids"][0])) and anc.get("local_path"):
                    pay["image_path"] = anc["local_path"]
                render_motion_card(template=str(sh.get("motion_template") or "formula_steps"), payload=pay, output_path=clip_out, duration=dur, aspect_ratio=ar, resolution=resolution, fps=fps)
            else:
                img_path = next((anc["local_path"] for aid in (sh.get("anchor_ids") or []) if (anc := anchors_by_id.get(aid)) and anc.get("asset_type", "image") == "image" and anc.get("local_path") and Path(anc["local_path"]).exists()), None)
                pay = {
                    "shot_badge": f"#{int(sh.get('index') or shots_rendered + 1):02d} · ANIMATIC $0 预演", "title": str(sh.get("title") or sid),
                    "meta": f"{sh.get('model') or 'seedance-2.5'} · {sh.get('mode') or 't2v'} · {dur:.1f}s", "action_prompt": str(sh.get("action_prompt") or ""),
                    "camera_note": " · ".join(x for x in (str(sh.get("camera") or ""), str(sh.get("lighting") or "")) if x),
                    "dialogue": str(sh.get("dialogue") or ""), "image_path": img_path, "show_inline_dialogue": False,
                }
                render_motion_card(template="animatic_card", payload=pay, output_path=clip_out, duration=dur, aspect_ratio=ar, resolution=resolution, fps=fps)

            actual_dur = probe_media(clip_out)["duration"]
            if dlg := str(sh.get("dialogue") or "").strip():
                subs_raw.append(SubtitleSegment(start=cursor + 0.08, end=max(cursor + 0.4, cursor + actual_dur - 0.08), text=dlg))
            cursor += actual_dur
            clip_paths.append(clip_out)
            shots_rendered += 1

    if not clip_paths:
        raise ValueError("工程分镜为空，无法生成 $0 预演片。请先通过 avt_create_project 创建至少一个镜头。")

    is_v = height > width or ar == "9:16"
    paged = paginate_subtitle_segments(subs_raw, is_vertical=is_v)
    srt_path, vtt_path, ass_path = _write_subtitle_bundle(paged, exports_dir, f"{slug}_animatic", width, height, ar)
    meta_file = _build_chapters_metadata_file([{"chapter_id": "animatic", "title": "Animatic Preview", "start": 0.0, "end": cursor}], exports_dir / "animatic_meta.txt")
    animatic_mp4 = exports_dir / f"{slug}_animatic.mp4"
    raw_anim, bgm_anim = make_sibling_tmp_path(animatic_mp4, suffix=".mp4"), make_sibling_tmp_path(animatic_mp4, suffix=".mp4")
    try:
        _concat_mp4s(clip_paths, raw_anim, anim_dir / "animatic_concat.txt")
        src_for_subs = raw_anim
        if bgm_path and Path(bgm_path).exists():
            bgm_vol = max(0.02, min(0.6, float(bgm_volume)))
            _run_ffmpeg(["-i", str(raw_anim), "-stream_loop", "-1", "-i", str(bgm_path), "-filter_complex", f"[1:a]{_AF_FMT},volume={bgm_vol:.3f}[bgm];[0:a]{_AF_FMT}[v0];[v0][bgm]amix=inputs=2:duration=first[aout]", "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", *_AENC_160K, "-shortest", str(bgm_anim)])
            src_for_subs = bgm_anim
        _burn_subtitles_unified(src_mp4=src_for_subs, out_mp4=animatic_mp4, ass_path=ass_path, meta_file=meta_file, segments=paged, work_dir=exports_dir, width=width, height=height, is_vertical=is_v, crf="22", include_meta=False)
    finally:
        raw_anim.unlink(missing_ok=True)
        bgm_anim.unlink(missing_ok=True)
        shutil.rmtree(anim_dir, ignore_errors=True)

    probe = probe_media(animatic_mp4)
    return {"animatic_mp4": str(animatic_mp4), "srt_path": str(srt_path), "vtt_path": str(vtt_path), "shots_rendered": shots_rendered, "duration": probe["duration"], "cost": 0.0, "probe": probe}


def _resolve_active_shot_video(shot: dict[str, Any]) -> str | None:
    takes, idx = shot.get("takes") or [], shot.get("active_take_index", -1)
    return takes[idx].get("local_video_path") if (takes and 0 <= idx < len(takes)) else (takes[-1].get("local_video_path") if takes else shot.get("local_video_path"))
