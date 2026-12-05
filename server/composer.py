"""FFmpeg mastering pipeline: spec normalization, EBU R128 loudnorm, ducking, ASS/SRT subtitles, chapter caching & commercial deliverables."""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from motion_renderer import load_font, resolve_dimensions, resolve_ffmpeg_bin, wrap_text

logger = logging.getLogger("avt.composer")


@dataclass
class SubtitleSegment:
    start: float
    end: float
    text: str


def probe_media(path: Path) -> dict[str, Any]:
    """Run ffprobe and return structured video/audio stream metadata."""
    ffprobe = resolve_ffmpeg_bin("ffprobe")
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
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

    duration = float(fmt.get("duration") or (v_stream or {}).get("duration") or 0.0)
    return {
        "path": str(path),
        "duration": round(duration, 3),
        "size_bytes": int(fmt.get("size") or path.stat().st_size),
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
    proc = subprocess.run([ffmpeg, "-y", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg command failed ({proc.returncode}): {proc.stderr[-800:]}")


def _ffmpeg_has_filter(filter_name: str) -> bool:
    try:
        ffmpeg = resolve_ffmpeg_bin("ffmpeg")
        proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, check=True)
        return f" {filter_name} " in proc.stdout
    except Exception:
        return False


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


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
    dest.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    idx = 1
    for seg in segments:
        txt = (seg.text or "").strip()
        if not txt:
            continue
        blocks.append(f"{idx}\n{_format_srt_time(seg.start)} --> {_format_srt_time(seg.end)}\n{txt}\n")
        idx += 1
    dest.write_text("\n".join(blocks), encoding="utf-8")
    return dest


def generate_ass(
    segments: list[SubtitleSegment],
    output_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    aspect_ratio: str = "16:9",
    font_name: str = "PingFang SC",
) -> Path:
    """Generate high-contrast CJK ASS subtitles with 9:16 Douyin/Xiaohongshu safe-zone avoidance."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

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
Style: Default,{font_name},{font_size},&H00FFFFFF,&H0000D7FF,&H00101218,&H90000000,-1,0,0,0,100,100,1,0,1,3.2,1.5,2,{margin_l},{margin_r},{margin_v},1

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

    dest.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return dest


def normalize_clip(
    input_path: Path,
    output_path: Path,
    *,
    width: int,
    height: int,
    fps: int = 30,
    external_audio_path: Path | None = None,
) -> Path:
    """Normalize arbitrary AI video or motion clip to uniform resolution, fps, yuv420p, and 48kHz stereo."""
    src = Path(input_path)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta = probe_media(src)

    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={fps},format=yuv420p"
    )

    if external_audio_path and Path(external_audio_path).exists():
        ext_audio = Path(external_audio_path)
        aud_meta = probe_media(ext_audio)
        target_dur = max(meta["duration"], aud_meta["duration"])
        pad_extra = max(0.0, target_dur - meta["duration"])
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
            "aresample=48000,apad",
            "-t",
            f"{target_dur:.3f}",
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
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "160k",
            str(dest),
        ]
    elif meta["has_audio"]:
        args = [
            "-i",
            str(src),
            "-vf",
            vf,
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
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "160k",
            str(dest),
        ]
    else:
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
            "-ar",
            "48000",
            "-ac",
            "2",
            "-b:a",
            "160k",
            "-shortest",
            str(dest),
        ]

    _run_ffmpeg(args)
    return dest


def _chapter_signature(chapter_clips: list[dict[str, Any]], width: int, height: int, fps: int) -> str:
    h = hashlib.sha256()
    h.update(f"{width}x{height}@{fps}".encode("utf-8"))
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
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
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
    meta_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return meta_path


def _render_subtitle_png(
    text: str,
    dest: Path,
    *,
    video_width: int,
    video_height: int,
    is_vertical: bool,
) -> Path:
    """Render a crisp anti-aliased RGBA CJK subtitle banner PNG for FFmpeg overlay fallback."""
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
) -> None:
    """Burn CJK subtitles via Pillow PNG banners + FFmpeg overlay filter (works without libass)."""
    sub_dir = work_dir / "_sub_pngs"
    sub_dir.mkdir(parents=True, exist_ok=True)

    valid_segs = [s for s in segments if (s.text or "").strip()]
    if not valid_segs:
        output_mp4.write_bytes(clean_mp4.read_bytes())
        return

    # Safe vertical placement: clears 22% bottom caption area on 9:16 Douyin/Xiaohongshu
    y_expr = f"H-h-{int(height * 0.22)}" if is_vertical else f"H-h-{int(height * 0.055)}"
    x_expr = f"(W-w)/2-{int(width * 0.04)}" if is_vertical else "(W-w)/2"

    # Batch overlays cleanly (handles both short clips and multi-chapter courses)
    input_args: list[str] = ["-i", str(clean_mp4), "-i", str(meta_file)]
    filter_parts: list[str] = []
    cur_label = "[0:v]"
    for idx, seg in enumerate(valid_segs):
        png_path = _render_subtitle_png(
            seg.text,
            sub_dir / f"sub_{idx:04d}.png",
            video_width=width,
            video_height=height,
            is_vertical=is_vertical,
        )
        input_args.extend(["-i", str(png_path)])
        inp_idx = idx + 2
        next_label = "[vout]" if idx == len(valid_segs) - 1 else f"[v{idx}]"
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
            "19",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
    )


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
) -> dict[str, Any]:
    """Master a multi-chapter project with incremental chapter caching, loudnorm, BGM ducking, ASS/SRT & MP4 chapters."""
    pdir = Path(project_dir)
    chapters_dir = pdir / "chapters"
    norm_dir = chapters_dir / "_norm"
    exports_dir = pdir / "exports"
    chapter_packs_dir = exports_dir / "chapters_pack"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    norm_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)

    aspect_ratio = str(project.get("aspect_ratio") or "16:9")
    resolution = str(project.get("resolution") or "1080p")
    width, height = resolve_dimensions(aspect_ratio, resolution)
    slug = str(project.get("slug") or project.get("project_id") or "avt_video")

    chapter_outputs: list[Path] = []
    chapter_bookmarks: list[dict[str, Any]] = []
    subtitle_segments: list[SubtitleSegment] = []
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

        sig = _chapter_signature(clips_spec, width, height, fps)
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
                    fps=fps,
                    external_audio_path=ext_aud,
                )
                norm_paths.append(norm_out)
                shot_durations.append(probe_media(norm_out)["duration"])

            if len(norm_paths) == 1:
                ch_mp4.write_bytes(norm_paths[0].read_bytes())
            else:
                clist = _write_concat_list(norm_paths, chapters_dir / f"{ch_id}_concat.txt")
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
                        str(ch_mp4),
                    ]
                )
            ch_sig_file.write_text(
                json.dumps({"signature": sig, "shot_durations": shot_durations}, indent=2),
                encoding="utf-8",
            )

        ch_start = cursor
        for item, dur in zip(clips_spec, shot_durations):
            if item["dialogue"]:
                subtitle_segments.append(
                    SubtitleSegment(start=cursor + 0.08, end=max(cursor + 0.4, cursor + dur - 0.08), text=item["dialogue"])
                )
            cursor += dur
        chapter_bookmarks.append({"chapter_id": ch_id, "title": ch_title, "start": ch_start, "end": cursor})
        chapter_outputs.append(ch_mp4)

    if not chapter_outputs:
        raise ValueError("工程中尚无已就绪的视频片段可供合成，请先运行镜头生成或纯代码动效渲染。")

    # 1. Merge chapters via lossless concat stream copy into raw master
    merged_raw = exports_dir / f"{slug}_merged_raw.mp4"
    if len(chapter_outputs) == 1:
        merged_raw.write_bytes(chapter_outputs[0].read_bytes())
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

    # 2. Generate MP4 chapter metadata + SRT + ASS subtitle tracks
    meta_file = _build_chapters_metadata_file(chapter_bookmarks, exports_dir / "chapters_meta.txt")
    srt_path = generate_srt(subtitle_segments, exports_dir / f"{slug}.srt")
    ass_path = generate_ass(
        subtitle_segments,
        exports_dir / f"{slug}.ass",
        width=width,
        height=height,
        aspect_ratio=aspect_ratio,
    )

    # 3. Deliverable #2: Clean master MP4 (BGM ducking + EBU R128 loudnorm + MP4 chapters, no burned subtitles)
    clean_mp4 = exports_dir / f"{slug}_clean.mp4"
    has_bgm = bgm_path is not None and Path(bgm_path).exists()

    if has_bgm:
        # Voice-ducked BGM + loudnorm
        bgm_vol = max(0.02, min(0.6, float(bgm_volume)))
        duck_filter = (
            f"[1:a]aloop=loop=-1:size=2e+09,aresample=48000,volume={bgm_vol:.3f}[bgm];"
            f"[0:a]asplit=2[voice][voice_sc];"
            f"[bgm][voice_sc]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=250[bgm_duck];"
            f"[voice][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2"
            + (",loudnorm=I=-16:TP=-1.5:LRA=11[aout]" if enable_loudnorm else "[aout]")
        )
        _run_ffmpeg(
            [
                "-i",
                str(merged_raw),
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
                "-movflags",
                "+faststart",
                str(clean_mp4),
            ]
        )
    elif enable_loudnorm:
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
                "loudnorm=I=-16:TP=-1.5:LRA=11",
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
                str(clean_mp4),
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
                str(clean_mp4),
            ]
        )

    # 4. Deliverable #1: Subtitled direct-publish MP4 (ASS filter if libass compiled, else Pillow PNG overlay)
    subtitled_mp4 = exports_dir / f"{slug}_subtitled.mp4"
    subtitles_burned = False
    is_vertical = height > width or aspect_ratio == "9:16"
    if burn_subtitles and subtitle_segments:
        if _ffmpeg_has_filter("ass"):
            ass_escaped = _escape_ffmpeg_filter_path(ass_path)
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
                    "19",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(subtitled_mp4),
                ]
            )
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
            )
            subtitles_burned = True
    else:
        subtitled_mp4.write_bytes(clean_mp4.read_bytes())

    # 5. Deliverable #3: Per-chapter standalone export pack
    exported_chapters: list[dict[str, Any]] = []
    if export_chapter_packs:
        chapter_packs_dir.mkdir(parents=True, exist_ok=True)
        for ch_mp4, bm in zip(chapter_outputs, chapter_bookmarks):
            dest_ch = chapter_packs_dir / f"{slug}_{bm['chapter_id']}.mp4"
            dest_ch.write_bytes(ch_mp4.read_bytes())
            exported_chapters.append(
                {
                    "chapter_id": bm["chapter_id"],
                    "title": bm["title"],
                    "path": str(dest_ch),
                    "duration": round(bm["end"] - bm["start"], 3),
                }
            )

    # Clean temporary raw concat file
    try:
        merged_raw.unlink(missing_ok=True)
    except OSError:
        pass

    final_probe = probe_media(subtitled_mp4)
    return {
        "subtitled_mp4": str(subtitled_mp4),
        "clean_mp4": str(clean_mp4),
        "srt_path": str(srt_path),
        "ass_path": str(ass_path),
        "subtitles_burned": subtitles_burned,
        "subtitle_count": len(subtitle_segments),
        "chapter_pack": exported_chapters,
        "chapters_reused": reused_chapters,
        "chapters_rebuilt": rebuilt_chapters,
        "probe": final_probe,
    }


def _resolve_active_shot_video(shot: dict[str, Any]) -> str | None:
    takes = shot.get("takes") or []
    idx = shot.get("active_take_index", -1)
    if takes and 0 <= idx < len(takes):
        return takes[idx].get("local_video_path")
    if takes:
        return takes[-1].get("local_video_path")
    return shot.get("local_video_path")
