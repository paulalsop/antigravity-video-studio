"""Bridge generating zero-shot voice cloning batch scripts for the /colab-gpu plugin."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from errors import atomic_write_json, atomic_write_text

DEFAULT_COLAB_FALLBACK_GPUS = ["T4", "L4", "A100", "G4"]


def build_colab_voice_bundle(
    *,
    project: dict[str, Any],
    reference_audio_filename: str,
    reference_transcript: str = "",
    engine: str = "cosyvoice2",
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate a self-contained Python batch TTS script + manifest for /colab-gpu execution.

    Supported engines:
      - "cosyvoice2" (FunAudioLLM/CosyVoice2-0.5B — low VRAM, works on T4/L4/A100/G4)
      - "indextts2"  (IndexTeam/IndexTTS-2 — expressive Chinese/English voice cloning)
    """
    norm_engine = "indextts2" if str(engine).lower().startswith("index") else "cosyvoice2"
    lines: list[dict[str, Any]] = []
    for ch in project.get("chapters") or []:
        for sh in ch.get("shots") or []:
            dialogue = str(sh.get("dialogue") or "").strip()
            if dialogue:
                lines.append(
                    {
                        "shot_id": sh["shot_id"],
                        "chapter_id": ch["chapter_id"],
                        "text": dialogue,
                        "target_duration": float(sh.get("duration") or 5.0),
                        "output_filename": f"{sh['shot_id']}_voice.wav",
                    }
                )

    manifest = {
        "project_id": project.get("project_id"),
        "project_title": project.get("title"),
        "engine": norm_engine,
        "reference_audio": reference_audio_filename,
        "reference_transcript": reference_transcript,
        "lines": lines,
    }

    script_code = _render_colab_tts_script(norm_engine)

    saved_files: dict[str, str] = {}
    if output_dir is not None:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        manifest_path = out / "voice_manifest.json"
        script_path = out / "run_avt_voice_clone.py"
        atomic_write_json(manifest_path, manifest)
        atomic_write_text(script_path, script_code)
        saved_files = {
            "manifest_path": str(manifest_path),
            "script_path": str(script_path),
        }

    return {
        "engine": norm_engine,
        "line_count": len(lines),
        "recommended_colab_workflow": [
            "1. Call colab_status to reuse any already-running GPU runtime.",
            f"2. If no GPU is running, call colab_start_gpu with fallback_accelerators={DEFAULT_COLAB_FALLBACK_GPUS}.",
            "3. Upload voice_manifest.json, run_avt_voice_clone.py, and the 5-10s reference audio via colab_files.",
            "4. Run python3 run_avt_voice_clone.py --manifest voice_manifest.json --out_dir ./voice_outputs via colab_bg_start.",
            "5. Download ./voice_outputs (per-shot .wav + voice_result_manifest.json) back to the project's assets/voice/ directory and bind via avt_colab_voice_script(bind_manifest_path=...).",
        ],
        "fallback_accelerators": DEFAULT_COLAB_FALLBACK_GPUS,
        "manifest": manifest,
        "script": script_code,
        "saved_files": saved_files,
    }


def _render_colab_tts_script(engine: str) -> str:
    return f'''#!/usr/bin/env python3
"""Antigravity Video Studio — Zero-Shot Voice Cloning Batch Runner ({engine}).

Designed to execute on Google Colab GPUs via /colab-gpu (T4 -> L4 -> A100 -> G4).
Produces per-shot 24kHz/48kHz .wav files and voice_result_manifest.json with exact durations.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

ENGINE = "{engine}"
CACHE_ROOT = Path("/content/avt_tts_cache")


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() / float(w.getframerate() or 24000), 3)


def ensure_environment() -> None:
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(CACHE_ROOT / "hf"))
    os.environ.setdefault("MODELSCOPE_CACHE", str(CACHE_ROOT / "modelscope"))
    marker = CACHE_ROOT / f".ready_{{ENGINE}}"
    if marker.exists():
        return
    if ENGINE == "cosyvoice2":
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "modelscope", "torchaudio", "soundfile"])
    else:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub", "torchaudio", "soundfile"])
    marker.write_text("ok", encoding="utf-8")


def synthesize_batch(manifest_path: Path, out_dir: Path) -> Path:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_audio = Path(manifest["reference_audio"])
    if not ref_audio.exists():
        raise FileNotFoundError(f"Reference audio not found: {{ref_audio}}")
    ref_text = manifest.get("reference_transcript", "")

    ensure_environment()
    results = []

    if ENGINE == "cosyvoice2":
        from modelscope import snapshot_download
        model_dir = snapshot_download("iic/CosyVoice2-0.5B", local_dir=str(CACHE_ROOT / "CosyVoice2-0.5B"))
        sys.path.insert(0, str(CACHE_ROOT / "CosyVoice"))
        from cosyvoice.cli.cosyvoice import CosyVoice2
        from cosyvoice.utils.file_utils import load_wav
        import torchaudio

        cosyvoice = CosyVoice2(model_dir, load_jit=False, load_trt=False, fp16=True)
        prompt_speech_16k = load_wav(str(ref_audio), 16000)
        for item in manifest.get("lines", []):
            out_wav = out_dir / item["output_filename"]
            chunks = []
            for out_chunk in cosyvoice.inference_zero_shot(item["text"], ref_text, prompt_speech_16k, stream=False):
                chunks.append(out_chunk["tts_speech"])
            import torch
            merged = torch.cat(chunks, dim=1)
            torchaudio.save(str(out_wav), merged, cosyvoice.sample_rate)
            results.append({{
                "shot_id": item["shot_id"],
                "audio_file": item["output_filename"],
                "duration_seconds": wav_duration(out_wav),
                "text": item["text"],
            }})
    else:
        from indextts.infer_v2 import IndexTTS2
        tts = IndexTTS2(
            cfg_path=str(CACHE_ROOT / "IndexTTS-2" / "config.yaml"),
            model_dir=str(CACHE_ROOT / "IndexTTS-2"),
            use_fp16=True,
        )
        for item in manifest.get("lines", []):
            out_wav = out_dir / item["output_filename"]
            tts.infer(spk_audio_prompt=str(ref_audio), text=item["text"], output_path=str(out_wav))
            results.append({{
                "shot_id": item["shot_id"],
                "audio_file": item["output_filename"],
                "duration_seconds": wav_duration(out_wav),
                "text": item["text"],
            }})

    result_manifest = out_dir / "voice_result_manifest.json"
    result_manifest.write_text(
        json.dumps(
            {{
                "project_id": manifest.get("project_id"),
                "engine": ENGINE,
                "tracks": results,
            }},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"Synthesized {{len(results)}} voice clips -> {{result_manifest}}")
    return result_manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, help="Path to voice_manifest.json")
    parser.add_argument("--out_dir", default="./voice_outputs", help="Output directory for WAV files")
    args = parser.parse_args()
    synthesize_batch(Path(args.manifest), Path(args.out_dir))
'''


def bind_voice_results_to_project(
    project: dict[str, Any],
    voice_result_manifest_path: Path,
) -> dict[str, Any]:
    """Bind downloaded Colab voice WAV outputs back to matching shots in project dict."""
    mpath = Path(voice_result_manifest_path)
    if not mpath.exists():
        raise FileNotFoundError(f"Voice result manifest not found: {mpath}")
    data = json.loads(mpath.read_text(encoding="utf-8"))
    base_dir = mpath.parent.resolve()
    by_shot = {str(t["shot_id"]): t for t in data.get("tracks") or [] if t.get("shot_id")}

    bound_count = 0
    for ch in project.get("chapters") or []:
        for sh in ch.get("shots") or []:
            hit = by_shot.get(str(sh.get("shot_id")))
            if hit:
                wav_path = (base_dir / Path(str(hit["audio_file"])).name).resolve()
                if not wav_path.is_relative_to(base_dir):
                    continue
                sh["external_audio_path"] = str(wav_path)
                if hit.get("duration_seconds"):
                    sh["external_audio_duration"] = float(hit["duration_seconds"])
                bound_count += 1
    return {
        "bound_shots": bound_count,
        "manifest_tracks": len(by_shot),
    }
