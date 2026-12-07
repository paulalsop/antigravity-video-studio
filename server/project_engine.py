"""Elastic Project -> Chapter[] -> Shot[] production state machine with Takes history,
atomic persistence, race-free concurrent budget reservation, cancellation, cost ledger & storyboard validation."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from aitoken_client import (
    AiTokenClient, compute_file_sha256, crop_image_for_aspect,
    make_idempotency_key, parse_aspect_ratio, prepare_video_request_payload,
)
from budget_guard import BudgetGuardManager
from composer import extract_last_frame
from errors import atomic_write_json, cleanup_stale_tmp_files
from motion_renderer import render_motion_card

logger = logging.getLogger("avt.project")

_ALLOWED_SHOT_UPDATE_FIELDS = frozenset({
    "title", "duration", "model", "mode", "resolution", "draft", "anchor_ids", "voice_anchor_id",
    "action_prompt", "style_tags", "camera", "lighting", "dialogue", "sfx_prompt",
    "no_embedded_text", "custom_prompt_override", "motion_template", "motion_payload",
    "chain_from_previous_last_frame",
})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", (text or "project").strip()).strip("-").lower().strip(".")
    return cleaned[:48] or f"avt-{int(time.time())}"


def _active_take(shot: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
    takes = shot.get("takes") or []
    idx = int(shot.get("active_take_index", len(takes) - 1))
    return (takes[idx], idx) if takes and 0 <= idx < len(takes) else (None, -1)


def _iter_shots(project: dict[str, Any]) -> list[dict[str, Any]]:
    return [sh for ch in project.get("chapters") or [] for sh in ch.get("shots") or []]


def compile_shot_prompt(shot: dict[str, Any], anchors_by_id: dict[str, dict[str, Any]] | None = None) -> str:
    """Compile the 5-dimensional structured director prompt (or return raw Director override)."""
    if override := (shot.get("custom_prompt_override") or "").strip():
        return override
    parts: list[str] = []
    if anchors_by_id and (names := [anc.get("name") or aid for aid in (shot.get("anchor_ids") or []) if (anc := anchors_by_id.get(aid))]):
        parts.append(f"主体保持参考图特征一致（{', '.join(names)}）。")
    if action := (shot.get("action_prompt") or shot.get("description") or "").strip():
        parts.append(action)
    visual_meta = [str(s).strip() for s in (shot.get("style_tags") or []) if str(s).strip()]
    visual_meta.extend(v for key in ("camera", "lighting") if (v := (shot.get(key) or "").strip()))
    if visual_meta:
        parts.append("视觉与运镜：" + "，".join(visual_meta) + "。")
    if dlg := (shot.get("dialogue") or "").strip():
        parts.append(f"人物清晰自然口播台词：「{dlg}」。")
    if sfx := (shot.get("sfx_prompt") or "").strip():
        parts.append(f"环境音效与配乐：{sfx}。")
    if shot.get("no_embedded_text", True):
        parts.append("画面纯净无任何内嵌字幕、无屏幕乱码文字、无水印。")
    return " ".join(parts).strip() or "电影级高清流畅动态画面，主体清晰稳定，画面无文字无水印。"


def normalize_shot_dict(raw: dict[str, Any], *, chapter_id: str, index: int) -> dict[str, Any]:
    kind = "motion_card" if str(raw.get("kind") or "").lower() == "motion_card" else "ai_video"
    takes = list(raw.get("takes") or [])
    return {
        "shot_id": str(raw.get("shot_id") or f"{chapter_id}_s{index:02d}"), "chapter_id": chapter_id, "index": index,
        "title": str(raw.get("title") or f"镜头 #{index:02d}"), "kind": kind,
        "duration": float(raw.get("duration") or (4.0 if kind == "motion_card" else 6.0)),
        "model": str(raw.get("model") or "seedance-2.5"), "mode": str(raw.get("mode") or "text_to_video"),
        "resolution": str(raw.get("resolution") or ("1080p" if kind == "motion_card" else "720p")),
        "draft": bool(raw.get("draft", False)) if kind == "ai_video" else False,
        "chain_from_previous_last_frame": bool(raw.get("chain_from_previous_last_frame", False)),
        "anchor_ids": list(raw.get("anchor_ids") or []), "voice_anchor_id": raw.get("voice_anchor_id"),
        "action_prompt": str(raw.get("action_prompt") or raw.get("description") or ""),
        "style_tags": list(raw.get("style_tags") or []), "camera": str(raw.get("camera") or ""),
        "lighting": str(raw.get("lighting") or ""), "dialogue": str(raw.get("dialogue") or ""),
        "sfx_prompt": str(raw.get("sfx_prompt") or ""), "no_embedded_text": bool(raw.get("no_embedded_text", True)),
        "custom_prompt_override": raw.get("custom_prompt_override"),
        "motion_template": str(raw.get("motion_template") or "formula_steps"),
        "motion_payload": dict(raw.get("motion_payload") or {}), "external_audio_path": raw.get("external_audio_path"),
        "status": str(raw.get("status") or "pending"), "progress": int(raw.get("progress") or 0),
        "error": raw.get("error"), "attempts": int(raw.get("attempts") or 0),
        "active_take_index": int(raw.get("active_take_index", len(takes) - 1 if takes else -1)), "takes": takes,
    }


def append_ledger_entry(
    project: dict[str, Any], *, operation: str, model: str, amount: float, currency: str = "CNY",
    shot_id: str | None = None, take_number: int | None = None, resolution: str | None = None,
    is_draft: bool = False, simulated: bool = False, task_id: str | None = None, note: str = "",
) -> dict[str, Any]:
    entry = {
        "entry_id": f"led_{secrets.token_hex(5)}", "timestamp": _utc_now_iso(), "operation": operation,
        "shot_id": shot_id, "take_number": take_number, "model": model, "resolution": resolution,
        "is_draft": bool(is_draft), "simulated": bool(simulated), "currency": currency.upper(),
        "amount": round(float(amount), 4), "task_id": task_id, "note": note,
    }
    project.setdefault("cost_ledger", []).append(entry)
    return entry


def _issue(code: str, shot_id: str | None, msg: str, hint: str) -> dict[str, Any]:
    return {"code": code, "shot_id": shot_id, "message": msg, "fix_hint": hint}


def validate_storyboard(
    project: dict[str, Any], *, budget_guard: BudgetGuardManager, currency: str = "CNY",
    available_balance: float | None = None, models_catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pre-flight validator catching duration, aspect, audio-visual, chaining & budget issues before spend."""
    blockers, warnings = [], []
    chapters = project.get("chapters") or []
    anchors_by_id = {str(a.get("anchor_id")): a for a in project.get("anchors") or []}
    project_ar = str(project.get("aspect_ratio") or "16:9")
    rw, rh = parse_aspect_ratio(project_ar)
    target_r = rw / rh

    if not chapters:
        blockers.append(_issue("EMPTY_CHAPTERS", None, "工程不包含任何章节（chapters 为空）。", "请通过 avt_create_project 传入至少 1 个章节与镜头。"))

    seen_ids: set[str] = set()
    flat_shots: list[dict[str, Any]] = []
    for ch in chapters:
        ch_shots = ch.get("shots") or []
        if not ch_shots:
            warnings.append(_issue("EMPTY_CHAPTER", None, f"章节 {ch.get('chapter_id')} 中没有镜头。", "为该章节添加镜头或移除空章节。"))
        for sh in ch_shots:
            sid = str(sh.get("shot_id") or "")
            if sid in seen_ids:
                blockers.append(_issue("DUPLICATE_SHOT_ID", sid, f"存在重复的镜头 ID '{sid}'。", "确保全工程内每个 shot_id 全局唯一。"))
            seen_ids.add(sid)
            flat_shots.append(sh)

    for aid, anc in anchors_by_id.items():
        if anc.get("asset_type", "image") == "image" and anc.get("local_path") and anc.get("crop_mode") == "none" and (p := Path(str(anc["local_path"]))).exists():
            try:
                with Image.open(p) as im:
                    aw, ah = im.size
                    if abs((aw / max(1, ah)) - target_r) / target_r > 0.25:
                        warnings.append(_issue("ANCHOR_ASPECT_MISMATCH", None, f"锚点图 '{anc.get('name', aid)}' ({aw}x{ah}) 与工程画幅 {project_ar} 差异较大且 crop_mode='none'。", "建议在 avt_prepare_anchor 或工作台首帧裁切器中选择 crop 或 blur_pad，防止 Seedance adaptive 变形或裁边。"))
            except Exception:
                pass

    for idx, sh in enumerate(flat_shots):
        sid, kind, dur = str(sh.get("shot_id") or f"#{idx + 1}"), str(sh.get("kind") or "ai_video"), float(sh.get("duration") or 0.0)
        if dur <= 0:
            blockers.append(_issue("INVALID_DURATION", sid, f"镜头 {sid} 时长无效 ({dur}s)。", "设置合理的正数时长（AI 镜头推荐 4–12 秒，动效卡推荐 3–10 秒）。"))
        elif kind == "ai_video" and (dur < 3.0 or dur > 15.0):
            warnings.append(_issue("AI_DURATION_OUT_OF_RANGE", sid, f"AI 镜头 {sid} 时长为 {dur}s，超出 Seedance 常规推荐范围（4–12s）。", "将单镜时长调整为 4–12s，长场景建议拆分为多个连贯镜头并开启尾帧续接。"))
        if kind != "ai_video":
            continue
        mode, has_vis, has_aud = str(sh.get("mode") or "text_to_video").lower(), False, bool(sh.get("voice_anchor_id"))
        for aid in sh.get("anchor_ids") or []:
            if not (anc := anchors_by_id.get(aid)):
                warnings.append(_issue("UNKNOWN_ANCHOR_REF", sid, f"镜头 {sid} 引用了尚未准备的锚点 ID '{aid}'。", "先调用 avt_prepare_anchor 创建对应锚点，或从 anchor_ids 移除无效 ID。"))
            elif anc.get("asset_type") == "audio":
                has_aud = True
            else:
                has_vis = True
        if sh.get("chain_from_previous_last_frame"):
            if idx == 0:
                warnings.append(_issue("CHAIN_ON_FIRST_SHOT", sid, f"第 1 个镜头 {sid} 开启了 chain_from_previous_last_frame，但没有上一镜可续接。", "关闭第 1 镜的 chain_from_previous_last_frame，或为其绑定首帧锚点图。"))
            else:
                has_vis = True
        if has_aud and not has_vis:
            blockers.append(_issue("REQUIRES_VISUAL_INPUT", sid, f"镜头 {sid} 绑定了参考音频但缺少视觉参考图（Seedance 强制要求 requires_visual_input）。", "使用 avt_prepare_anchor 为该镜头绑定一张角色/虚拟形象图，避免提交时直接 422 报错。"))
        if mode in ("first_frame", "first_last_frame") and not has_vis:
            warnings.append(_issue("MISSING_FIRST_FRAME_ANCHOR", sid, f"镜头 {sid} 使用 mode='{mode}' 但未绑定首帧图锚点或开启上一镜尾帧续接。", "调用 avt_prepare_anchor 绑定首帧图，或将 mode 改为 text_to_video。"))
        if not (sh.get("action_prompt") or sh.get("custom_prompt_override")):
            warnings.append(_issue("EMPTY_ACTION_PROMPT", sid, f"镜头 {sid} 缺少画面动作描述（action_prompt）。", "补充具体物理动作、运镜与光影描述以降低抽卡废片率。"))

    est = budget_guard.estimate_project_cost(project, currency=currency, models_catalog=models_catalog)
    cfg, sym = budget_guard.get_config(), est["currency_symbol"]
    if est["exceeds_project_budget"]:
        warnings.append(_issue("EXCEEDS_PROJECT_BUDGET", None, f"预估总费 {sym}{est['estimated_total_configured']:.2f} 超出工程预算上限 {sym}{est['project_budget_limit']:.2f}。", f"可先用 draft=true 480p 样片模式（约 {sym}{est['estimated_all_draft_480p']:.2f}）或运行 $0 免费预演 avt_preview_animatic，亦可调高 budget_limit。"))
    if available_balance is not None and (floor := cfg.floor_for_currency(currency)) is not None and (available_balance - est["estimated_total_configured"]) < floor:
        warnings.append(_issue("BELOW_BALANCE_FLOOR", None, f"当前余额 {sym}{available_balance:.2f} 扣除全片预估 {sym}{est['estimated_total_configured']:.2f} 后将低于保底水位 {sym}{floor:.2f}。", "建议先跑首章试拍（pilot_only=true）或 480p 样片，确认后再决定是否充值或调整护栏。"))
    if est["recommend_pilot_first"] and not project.get("pilot_approved"):
        warnings.append(_issue("PILOT_GATE_ACTIVE", None, "检测到多章节/长视频工程，首次批量拍摄请先使用 pilot_only=true 试拍第 1 章。", "先调用 avt_run_shots(pilot_only=true)，待用户确认后再传 approve_pilot=true。"))

    return {
        "valid": len(blockers) == 0, "blocking_errors": blockers, "warnings": warnings,
        "summary": {
            "chapters": len(chapters), "total_shots": len(flat_shots), "ai_shots": est["ai_shots_count"],
            "motion_card_shots": est["motion_card_shots_count"], "total_duration_seconds": est["total_duration_seconds"],
            "aspect_ratio": project_ar, "blocking_error_count": len(blockers), "warning_count": len(warnings),
        },
        "cost_estimate": est,
    }


class ProjectManager:
    """Manages AVT video projects on disk + recent project index with atomic writes & concurrency safety."""

    def __init__(self, data_dir: Path, default_projects_root: Path | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.data_dir / "projects_index.json"
        self._has_custom_projects_root = default_projects_root is not None
        self.default_projects_root = Path(default_projects_root) if default_projects_root else (Path.home() / "avt-projects")
        self._lock = threading.RLock()
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._active_tasks: dict[str, dict[str, str]] = {}

    def _load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    @staticmethod
    def _build_project_listing_entry(data: dict[str, Any], pdir: Path) -> dict[str, Any]:
        all_shots = _iter_shots(data)
        return {
            "project_id": str(data.get("project_id") or pdir.name), "slug": str(data.get("slug") or pdir.name),
            "title": str(data.get("title") or pdir.name), "track": str(data.get("track") or "education"),
            "aspect_ratio": str(data.get("aspect_ratio") or "16:9"), "shot_count": len(all_shots),
            "succeeded_shots": sum(1 for sh in all_shots if sh.get("status") == "succeeded"),
            "updated_at": str(data.get("updated_at") or ""),
            "total_cost": round(float(data.get("charged_amount") or 0.0), 4), "project_dir": str(pdir.resolve()),
        }

    def register_in_index(self, project: dict[str, Any], project_dir: Path) -> None:
        with self._lock:
            entries = [e for e in self._load_index() if e.get("project_id") != project["project_id"]]
            atomic_write_json(self.index_path, [self._build_project_listing_entry(project, project_dir), *entries][:30])

    def list_projects(self, *, scan_disk: bool = True, track: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            by_dir: dict[str, dict[str, Any]] = {}

            def _ingest(pdir: Path) -> None:
                pjson = pdir / "project.json"
                if not pjson.exists() or (resolved := str(pdir.resolve())) in by_dir:
                    return
                try:
                    if isinstance(data := json.loads(pjson.read_text(encoding="utf-8")), dict):
                        by_dir[resolved] = self._build_project_listing_entry(data, pdir)
                except Exception:
                    return

            for e in self._load_index():
                if raw_dir := e.get("project_dir"):
                    _ingest(Path(raw_dir))
            if scan_disk:
                roots = [self.default_projects_root]
                if not self._has_custom_projects_root and (cwd_root := Path.cwd() / "avt-projects").resolve() != self.default_projects_root.resolve():
                    roots.append(cwd_root)
                for root in roots:
                    if root.exists() and root.is_dir():
                        for child in sorted(root.iterdir()):
                            if child.is_dir():
                                _ingest(child)
            results = sorted((r for r in by_dir.values() if not track or r.get("track") == track), key=lambda r: str(r.get("updated_at") or ""), reverse=True)
            return results[: max(1, int(limit))]

    def resolve_project_dir(self, project_id_or_dir: str | None = None) -> Path:
        if project_id_or_dir:
            cand = Path(project_id_or_dir)
            if (cand / "project.json").exists():
                return cand.resolve()
            if cand.name == "project.json" and cand.exists():
                return cand.parent.resolve()
            for e in self.list_projects():
                if e["project_id"] == project_id_or_dir or e["slug"] == project_id_or_dir:
                    return Path(e["project_dir"]).resolve()
            raise FileNotFoundError(f"未找到工程 '{project_id_or_dir}'。")
        if not (recent := self.list_projects()):
            raise FileNotFoundError("当前尚无活跃工程，请先使用 avt_create_project 创建视频工程。")
        return Path(recent[0]["project_dir"]).resolve()

    def load_project(self, project_id_or_dir: str | None = None) -> tuple[dict[str, Any], Path]:
        pdir = self.resolve_project_dir(project_id_or_dir)
        with self._lock:
            data = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
        data.setdefault("cost_ledger", [])
        return data, pdir

    def save_project(self, project: dict[str, Any], project_dir: Path) -> dict[str, Any]:
        pdir = Path(project_dir)
        if not (pdir / "exports").exists():
            pdir.mkdir(parents=True, exist_ok=True)
            for sub in ("assets", "takes", "chapters", "exports"):
                (pdir / sub).mkdir(exist_ok=True)
        with self._lock:
            project.setdefault("cost_ledger", [])
            self._recalculate_spend(project)
            project["updated_at"] = _utc_now_iso()
            atomic_write_json(pdir / "project.json", project)
            self.register_in_index(project, pdir)
        return project

    def _reindex_shots(self, project: dict[str, Any]) -> None:
        idx = 1
        for ch in project.get("chapters") or []:
            ch_id = ch.get("chapter_id", "ch01")
            for sh in ch.get("shots") or []:
                sh["index"], sh["chapter_id"] = idx, ch_id
                idx += 1

    def create_or_update_project(
        self, *, title: str, track: str = "education", aspect_ratio: str = "16:9", resolution: str = "1080p",
        budget_limit: float | None = None, chapters: list[dict[str, Any]] | None = None,
        anchors: list[dict[str, Any]] | None = None, slug: str | None = None,
        projects_root: Path | None = None, project_id: str | None = None,
    ) -> tuple[dict[str, Any], Path]:
        root = (Path(projects_root) if projects_root else self.default_projects_root).resolve()
        proj_slug = slugify(slug or title)
        pdir = (root / proj_slug).resolve()
        if not pdir.is_relative_to(root):
            raise ValueError("Invalid project slug escaping projects root.")

        existing: dict[str, Any] = {}
        existing_shots: dict[str, dict[str, Any]] = {}
        if (pdir / "project.json").exists():
            try:
                existing = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
                existing_shots = {str(sh.get("shot_id")): sh for sh in _iter_shots(existing)}
            except Exception:
                existing = {}

        norm_chapters, gidx = [], 1
        for ci, raw_ch in enumerate(chapters if chapters is not None else existing.get("chapters") or [], start=1):
            ch_id, norm_shots = str(raw_ch.get("chapter_id") or f"ch{ci:02d}"), []
            for raw_sh in raw_ch.get("shots") or []:
                sh_norm = normalize_shot_dict(raw_sh, chapter_id=ch_id, index=gidx)
                if (prev := existing_shots.get(sh_norm["shot_id"])) and not raw_sh.get("takes") and prev.get("takes"):
                    sh_norm.update({k: prev[k] for k in ("takes", "active_take_index", "status", "attempts") if k in prev})
                norm_shots.append(sh_norm)
                gidx += 1
            norm_chapters.append({"chapter_id": ch_id, "title": str(raw_ch.get("title") or f"第 {ci} 章"), "shots": norm_shots})

        project: dict[str, Any] = {
            "project_id": existing.get("project_id") or project_id or proj_slug, "slug": proj_slug, "title": title,
            "track": track if track in ("education", "ecommerce", "game_cg") else "education",
            "aspect_ratio": aspect_ratio, "resolution": resolution,
            "budget_limit": budget_limit if budget_limit is not None else existing.get("budget_limit"),
            "pilot_approved": bool(existing.get("pilot_approved", False)),
            "anchors": anchors if anchors is not None else list(existing.get("anchors") or []),
            "chapters": norm_chapters, "deliverables": existing.get("deliverables") or {},
            "cost_ledger": list(existing.get("cost_ledger") or []),
            "charged_amount": float(existing.get("charged_amount") or 0.0),
            "reserved_amount": float(existing.get("reserved_amount") or 0.0),
            "created_at": existing.get("created_at") or _utc_now_iso(), "updated_at": _utc_now_iso(),
        }
        self.save_project(project, pdir)
        return project, pdir

    def find_shot(self, project: dict[str, Any], shot_id: str) -> tuple[dict[str, Any], dict[str, Any], int]:
        for ch in project.get("chapters") or []:
            for idx, sh in enumerate(ch.get("shots") or []):
                if sh["shot_id"] == shot_id:
                    return ch, sh, idx
        raise KeyError(f"未在工程中找到镜头 '{shot_id}'。")

    def _adjacent_shot(self, project: dict[str, Any], shot_id: str, delta: int) -> dict[str, Any] | None:
        shots = _iter_shots(project)
        for i, sh in enumerate(shots):
            if sh["shot_id"] == shot_id:
                j = i + delta
                return shots[j] if 0 <= j < len(shots) else None
        return None

    def find_previous_shot(self, project: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
        return self._adjacent_shot(project, shot_id, -1)

    def find_next_shot(self, project: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
        return self._adjacent_shot(project, shot_id, 1)

    def add_or_update_anchor(self, project_id_or_dir: str | None, anchor: dict[str, Any]) -> tuple[dict[str, Any], Path]:
        project, pdir = self.load_project(project_id_or_dir)
        anchors = project.setdefault("anchors", [])
        idx = next((i for i, a in enumerate(anchors) if a.get("anchor_id") == anchor["anchor_id"]), None)
        if idx is not None:
            anchors[idx] = anchor
        else:
            anchors.append(anchor)
        self.save_project(project, pdir)
        return project, pdir

    def _mutate_take(self, project_id_or_dir: str | None, shot_id: str, take_number: int, *, toggle_star: bool) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        for idx, tk in enumerate(shot.get("takes") or []):
            if int(tk.get("take_number", idx + 1)) == int(take_number):
                if toggle_star:
                    tk["starred"] = not bool(tk.get("starred", False))
                if not toggle_star or tk["starred"]:
                    shot["active_take_index"] = idx
                self.save_project(project, pdir)
                return shot
        raise ValueError(f"镜头 {shot_id} 不存在 Take #{take_number}。")

    def select_take(self, project_id_or_dir: str | None, shot_id: str, take_number: int) -> dict[str, Any]:
        return self._mutate_take(project_id_or_dir, shot_id, take_number, toggle_star=False)

    def toggle_take_star(self, project_id_or_dir: str | None, shot_id: str, take_number: int) -> dict[str, Any]:
        return self._mutate_take(project_id_or_dir, shot_id, take_number, toggle_star=True)

    def reorder_shots(
        self, project_id_or_dir: str | None, *, chapter_id: str | None = None,
        ordered_shot_ids: list[str] | None = None, move_shot_id: str | None = None, direction: str | None = None,
    ) -> tuple[dict[str, Any], Path]:
        project, pdir = self.load_project(project_id_or_dir)
        if move_shot_id and direction in ("up", "down"):
            ch, _, idx = self.find_shot(project, move_shot_id)
            shots, swap = ch["shots"], idx - 1 if direction == "up" else idx + 1
            if 0 <= swap < len(shots):
                shots[idx], shots[swap] = shots[swap], shots[idx]
        elif chapter_id and ordered_shot_ids:
            ch = next((c for c in project.get("chapters") or [] if c["chapter_id"] == chapter_id), None)
            if not ch:
                raise KeyError(f"未在工程中找到章节 '{chapter_id}'。")
            by_id, seen, reordered = {s["shot_id"]: s for s in ch.get("shots") or []}, set(), []
            for sid in ordered_shot_ids:
                if sid in by_id and sid not in seen:
                    reordered.append(by_id[sid])
                    seen.add(sid)
            reordered.extend(s for s in ch.get("shots") or [] if s["shot_id"] not in seen)
            ch["shots"] = reordered
        else:
            raise ValueError("请提供 (chapter_id + ordered_shot_ids) 或 (move_shot_id + direction='up'|'down')。")
        self._reindex_shots(project)
        self.save_project(project, pdir)
        return project, pdir

    def chain_last_frame_to_next(self, project_id_or_dir: str | None, shot_id: str) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        if (next_shot := self.find_next_shot(project, shot_id)) is None:
            raise ValueError(f"镜头 {shot_id} 已是最后一个镜头，没有下一镜可供尾帧续接。")
        tk, idx = _active_take(shot)
        if tk is None:
            raise ValueError(f"镜头 {shot_id} 尚未生成任何 Take，无法提取尾帧。")
        lf_path = Path(tk["local_last_frame_path"]) if tk.get("local_last_frame_path") else None
        if not lf_path or not lf_path.exists():
            vp_str = tk.get("local_video_path")
            if not vp_str or not Path(vp_str).exists():
                raise FileNotFoundError(f"镜头 {shot_id} 缺少本地视频文件，无法提取尾帧。")
            lf_path = pdir / "assets" / f"{shot_id}_take{tk.get('take_number', idx + 1)}_last_frame.png"
            extract_last_frame(Path(vp_str), lf_path)
            tk["local_last_frame_path"] = str(lf_path.resolve())

        adapted = crop_image_for_aspect(lf_path, str(project.get("aspect_ratio") or "16:9"), mode="crop", output_path=pdir / "assets" / f"{next_shot['shot_id']}_from_{shot_id}_first.png")
        aid = f"tail_{shot_id}"
        anchor = {
            "anchor_id": aid, "name": f"#{shot['index']:02d} 尾帧续接", "asset_type": "image",
            "local_path": str(adapted.resolve()), "sha256": compute_file_sha256(adapted),
            "asset_id": None, "crop_mode": "crop", "aspect_ratio": project.get("aspect_ratio", "16:9"), "status": "local_ready",
        }
        anchors = project.setdefault("anchors", [])
        anchors[:] = [a for a in anchors if a.get("anchor_id") != aid] + [anchor]
        next_shot["chain_from_previous_last_frame"] = True
        if next_shot.get("kind") == "ai_video":
            next_shot["mode"] = "first_frame"
        if aid not in (next_shot.get("anchor_ids") or []):
            next_shot.setdefault("anchor_ids", []).insert(0, aid)
        self.save_project(project, pdir)
        return {"source_shot_id": shot_id, "target_shot_id": next_shot["shot_id"], "anchor": anchor, "last_frame_path": str(adapted.resolve())}

    def update_shot_5d(self, project_id_or_dir: str | None, shot_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        cleaned: dict[str, Any] = {}
        for k, v in updates.items():
            if k not in _ALLOWED_SHOT_UPDATE_FIELDS:
                continue
            if k == "duration":
                dur = float(v)
                if not math.isfinite(dur) or not (0.5 <= dur <= 60.0):
                    raise ValueError(f"duration 必须为 0.5–60.0 秒之间的有限数值，收到: {v}")
                cleaned[k] = round(dur, 2)
            elif k in ("anchor_ids", "style_tags"):
                if isinstance(v, str):
                    cleaned[k] = [v.strip()] if v.strip() else []
                elif isinstance(v, (list, tuple)):
                    cleaned[k] = [str(x).strip() for x in v if str(x).strip()]
                else:
                    raise ValueError(f"{k} 必须为字符串列表。")
            elif k == "motion_payload":
                if not isinstance(v, dict):
                    raise ValueError("motion_payload 必须为 JSON 对象 (dict)。")
                cleaned[k] = v
            else:
                cleaned[k] = v
        shot.update(cleaned)
        self.save_project(project, pdir)
        return shot

    def _recalculate_spend(self, project: dict[str, Any]) -> None:
        shots = _iter_shots(project)
        charged = sum(float(tk.get("charged_amount") or 0.0) for sh in shots for tk in sh.get("takes") or [])
        charged += sum(float(e.get("amount") or 0.0) for e in project.get("cost_ledger") or [] if e.get("operation") == "image_anchor" and not e.get("simulated"))
        reserved = sum(float(sh.get("reserved_amount") or 0.0) for sh in shots if sh.get("status") in ("submitting", "running"))
        project["charged_amount"] = round(max(0.0, charged), 4)
        project["reserved_amount"] = round(max(0.0, reserved), 4)

    async def cancel_project_run(self, project_id_or_dir: str | None, *, client: AiTokenClient | None = None) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        pid = project["project_id"]
        if (ev := self._cancel_events.get(pid)) is not None:
            ev.set()
        cancelled, upstream, active_map = [], [], dict(self._active_tasks.get(pid) or {})
        for sh in _iter_shots(project):
            if sh.get("status") in ("submitting", "running", "queued"):
                sh["status"], sh["reserved_amount"], sh["error"] = "cancelled", 0.0, "任务已取消（已完成镜头断点已保留）"
                cancelled.append(sh["shot_id"])
                if (tid := active_map.get(sh["shot_id"])) and client is not None:
                    upstream.append(await client.cancel_video_generation(tid))
        removed = cleanup_stale_tmp_files(pdir)
        self.save_project(project, pdir)
        return {"project_id": pid, "cancelled_shots": cancelled, "upstream_cancels": upstream, "cleaned_tmp_files": len(removed)}

    async def execute_single_shot(
        self, *, project: dict[str, Any], project_dir: Path, shot: dict[str, Any], previous_shot: dict[str, Any] | None,
        client: AiTokenClient | None, budget_guard: BudgetGuardManager, currency: str = "CNY",
        available_balance: float | None = None, override_draft: bool | None = None, is_pilot: bool = False,
        force_reroll: bool = False, dry_run: bool = False, poll_interval: float = 2.0,
        budget_lock: asyncio.Lock | None = None, balance_tracker: dict[str, float | None] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        takes_dir = project_dir / "takes"
        takes_dir.mkdir(parents=True, exist_ok=True)
        anchors_by_id = {a["anchor_id"]: a for a in project.get("anchors") or []}
        if cancel_event is not None and cancel_event.is_set():
            return {"shot_id": shot["shot_id"], "status": "cancelled", "progress_pct": 0}

        if not force_reroll and not dry_run and shot.get("status") == "succeeded":
            act_tk, _ = _active_take(shot)
            if act_tk and (vp := act_tk.get("local_video_path")) and Path(vp).exists() and Path(vp).stat().st_size > 0:
                return {"shot_id": shot["shot_id"], "status": "skipped_resumed", "progress_pct": 100, "eta_sec": 0, "take": act_tk}

        take_num = len(shot.get("takes") or []) + 1
        if shot["kind"] == "motion_card":
            shot["status"], shot["progress"] = "running", 25
            pay = dict(shot.get("motion_payload") or {})
            pay.setdefault("title", shot.get("title") or "")
            if shot.get("dialogue") and "dialogue" not in pay:
                pay["dialogue"] = shot["dialogue"]
            if not pay.get("image_path") and shot.get("anchor_ids") and (anc := anchors_by_id.get(shot["anchor_ids"][0])) and anc.get("local_path"):
                pay["image_path"] = anc["local_path"]
            try:
                res = await asyncio.to_thread(
                    render_motion_card, template=shot.get("motion_template", "formula_steps"), payload=pay,
                    output_path=takes_dir / f"{shot['shot_id']}_take{take_num}_motion.mp4",
                    duration=float(shot.get("duration") or 4.0), aspect_ratio=str(project.get("aspect_ratio") or "16:9"),
                    resolution=str(project.get("resolution") or "1080p"), fps=60,
                )
            except asyncio.CancelledError:
                shot["status"] = "cancelled"
                self.save_project(project, project_dir)
                raise
            take = {
                "take_number": take_num, "task_id": None, "kind": "motion_card", "template": res["template"],
                "resolution": f"{res['width']}x{res['height']}", "is_draft": False, "starred": False,
                "local_video_path": res["output_path"], "local_last_frame_path": None, "charged_amount": 0.0,
                "prompt_used": json.dumps(pay, ensure_ascii=False), "created_at": _utc_now_iso(),
            }
            shot.setdefault("takes", []).append(take)
            shot["active_take_index"], shot["status"], shot["progress"], shot["error"] = len(shot["takes"]) - 1, "succeeded", 100, None
            append_ledger_entry(project, operation="motion_card", model=f"code:{res['template']}", amount=0.0, currency=currency, shot_id=shot["shot_id"], take_number=take_num, resolution=take["resolution"], note="纯代码 60fps 动效卡渲染（¥0.00）")
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "succeeded", "progress_pct": 100, "eta_sec": 0, "cost_estimate": 0.0, "take": take}

        eff_draft = bool(shot.get("draft")) if override_draft is None else bool(override_draft)
        est_cost = budget_guard.estimate_shot_cost(shot, currency=currency, override_draft=eff_draft)
        if dry_run:
            compiled = compile_shot_prompt(shot, anchors_by_id)
            append_ledger_entry(project, operation="animatic_dry_run", model=str(shot.get("model") or "seedance-2.5"), amount=0.0, currency=currency, shot_id=shot["shot_id"], resolution="480p" if eff_draft else str(shot.get("resolution") or "720p"), is_draft=eff_draft, simulated=True, note=f"干跑模拟预估花费 {est_cost:.2f}（未真实扣费）")
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "dry_run_simulated", "progress_pct": 100, "eta_sec": 0, "cost_estimate": est_cost, "would_use_model": shot.get("model") or "seedance-2.5", "would_use_draft": eff_draft, "compiled_prompt_preview": compiled[:200]}

        if client is None:
            raise RuntimeError("AiTokenClient is required to execute ai_video shots.")
        total_chapters = len(project.get("chapters") or [])
        total_ai = sum(1 for s in _iter_shots(project) if s.get("kind") == "ai_video")

        async def _reserve() -> tuple[bool, str | None]:
            self._recalculate_spend(project)
            cur_bal = balance_tracker["remaining"] if balance_tracker is not None else available_balance
            ok, reason = budget_guard.check_can_submit(
                available_balance=cur_bal, project_spent=float(project.get("charged_amount") or 0.0),
                project_reserved=float(project.get("reserved_amount") or 0.0), project_budget=project.get("budget_limit"),
                estimated_next_cost=est_cost, currency=currency, is_pilot=is_pilot,
                pilot_approved=bool(project.get("pilot_approved", False)), total_chapters=total_chapters, total_ai_shots=total_ai,
            )
            if not ok:
                shot["status"], shot["error"] = "paused_budget", reason
                self.save_project(project, project_dir)
                return False, reason
            shot["status"], shot["progress"], shot["reserved_amount"] = "submitting", 5, est_cost
            if balance_tracker is not None and balance_tracker["remaining"] is not None:
                balance_tracker["remaining"] = round(balance_tracker["remaining"] - est_cost, 4)
            self.save_project(project, project_dir)
            return True, None

        if budget_lock is not None:
            async with budget_lock:
                ok_res, block_reason = await _reserve()
        else:
            ok_res, block_reason = await _reserve()
        if not ok_res:
            return {"shot_id": shot["shot_id"], "status": "paused_budget", "progress_pct": 0, "cost_estimate": est_cost, "reason": block_reason}

        task_id, released = None, False

        async def _release(actual_spent: float = 0.0) -> None:
            nonlocal released
            if not released:
                released = True
                shot["reserved_amount"] = 0.0
                if balance_tracker is not None and balance_tracker["remaining"] is not None:
                    balance_tracker["remaining"] = round(balance_tracker["remaining"] + (est_cost - actual_spent), 4)

        try:
            first_frame_id, ref_imgs, ref_aud_id, mode = None, [], None, str(shot.get("mode") or "text_to_video")
            if shot.get("chain_from_previous_last_frame") and previous_shot is not None:
                ptk, _ = _active_take(previous_shot)
                if ptk:
                    lf_p = Path(ptk["local_last_frame_path"]) if ptk.get("local_last_frame_path") else None
                    if (not lf_p or not lf_p.exists()) and ptk.get("local_video_path") and Path(ptk["local_video_path"]).exists():
                        lf_p = project_dir / "assets" / f"{previous_shot['shot_id']}_extracted_last.png"
                        await asyncio.to_thread(extract_last_frame, Path(ptk["local_video_path"]), lf_p)
                        ptk["local_last_frame_path"] = str(lf_p.resolve())
                    if lf_p and lf_p.exists():
                        cropped = crop_image_for_aspect(lf_p, str(project.get("aspect_ratio") or "16:9"), mode="crop", output_path=project_dir / "assets" / f"{shot['shot_id']}_chained_first.png")
                        first_frame_id = (await client.upload_and_register_asset(cropped, asset_type="image"))["asset_id"]
                        mode = "first_frame"

            for aid in shot.get("anchor_ids") or []:
                if not (anc := anchors_by_id.get(aid)):
                    continue
                atype, asset_id = anc.get("asset_type", "image"), anc.get("asset_id")
                if not asset_id and anc.get("local_path") and Path(anc["local_path"]).exists():
                    src_p = Path(anc["local_path"])
                    if atype == "image" and mode in ("first_frame", "first_last_frame") and first_frame_id is None:
                        src_p = crop_image_for_aspect(src_p, str(project.get("aspect_ratio") or "16:9"), mode=anc.get("crop_mode", "crop"), output_path=project_dir / "assets" / f"{aid}_adapted.png")
                    up = await client.upload_and_register_asset(src_p, asset_type=atype)
                    asset_id = anc["asset_id"] = up["asset_id"]
                    anc["sha256"], anc["status"] = up.get("sha256"), "available"
                if asset_id:
                    if atype == "audio":
                        ref_aud_id = asset_id
                    elif mode in ("first_frame", "first_last_frame") and first_frame_id is None:
                        first_frame_id = asset_id
                    else:
                        ref_imgs.append(asset_id)

            if shot.get("voice_anchor_id") and not ref_aud_id and (v_anc := anchors_by_id.get(shot["voice_anchor_id"])) and v_anc.get("asset_id"):
                ref_aud_id = v_anc["asset_id"]

            compiled = compile_shot_prompt(shot, anchors_by_id)
            payload = prepare_video_request_payload(
                prompt=compiled, model=str(shot.get("model") or "seedance-2.5"), mode=mode,
                aspect_ratio=str(project.get("aspect_ratio") or "16:9"), duration=int(round(float(shot.get("duration") or 5.0))),
                resolution=str(shot.get("resolution") or "720p"), draft=eff_draft,
                first_frame_asset_id=first_frame_id, reference_image_asset_ids=ref_imgs or None,
                reference_audio_asset_id=ref_aud_id, generate_audio=True,
            )
            shot["attempts"], shot["progress"] = int(shot.get("attempts") or 0) + 1, 10
            idem = make_idempotency_key(project["project_id"], shot["shot_id"], shot["attempts"], suffix="draft" if eff_draft else "prod")
            self.save_project(project, project_dir)

            sub_resp = await client.submit_video_generation(payload, idempotency_key=idem)
            task_id = str(sub_resp.get("id") or sub_resp.get("task_id"))
            self._active_tasks.setdefault(project["project_id"], {})[shot["shot_id"]] = task_id
            shot["status"], shot["progress"] = "running", 25
            self.save_project(project, project_dir)

            def _on_prog(d: dict[str, Any]) -> None:
                pct = d.get("progress_pct") if d.get("progress_pct") is not None else d.get("progress")
                if pct is not None:
                    shot["progress"] = int(pct)
                else:
                    shot["status"] = "submitting" if d.get("phase") == "submitting" else "running"

            final_data = await client.poll_video_generation(task_id, poll_interval=poll_interval, cancel_event=cancel_event, on_progress=_on_prog)
            dl = await client.download_task_outputs(final_data, dest_dir=takes_dir, stem=f"{shot['shot_id']}_take{take_num}")
            charged = float(final_data.get("charged_amount") or est_cost)
            take = {
                "take_number": take_num, "task_id": task_id, "kind": "ai_video", "model": payload["model"],
                "resolution": final_data.get("resolution") or payload["resolution"], "is_draft": eff_draft, "starred": False,
                "local_video_path": dl["local_video_path"], "local_last_frame_path": dl["local_last_frame_path"],
                "charged_amount": round(charged, 4), "prompt_used": compiled, "created_at": _utc_now_iso(),
            }
            shot.setdefault("takes", []).append(take)
            shot["active_take_index"], shot["status"], shot["progress"], shot["error"] = len(shot["takes"]) - 1, "succeeded", 100, None
            await _release(actual_spent=charged)
            append_ledger_entry(project, operation="ai_video", model=payload["model"], amount=charged, currency=currency, shot_id=shot["shot_id"], take_number=take_num, resolution=str(take["resolution"]), is_draft=eff_draft, task_id=task_id, note="480p 样片试拍" if eff_draft else "成片镜头生成")
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "succeeded", "progress_pct": 100, "eta_sec": 0, "cost_estimate": round(charged, 4), "take": take}
        except asyncio.CancelledError:
            shot["status"], shot["error"] = "cancelled", "任务已取消"
            await _release(0.0)
            if task_id and client is not None:
                try:
                    await client.cancel_video_generation(task_id)
                except Exception:
                    pass
            cleanup_stale_tmp_files(takes_dir)
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "cancelled", "progress_pct": shot.get("progress", 0)}
        except Exception as exc:
            shot["status"], shot["error"] = "failed", str(exc)
            await _release(0.0)
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "failed", "progress_pct": shot.get("progress", 0), "cost_estimate": est_cost, "error": str(exc)}
        finally:
            self._active_tasks.get(project["project_id"], {}).pop(shot["shot_id"], None)

    async def run_shots(
        self, *, project_id_or_dir: str | None, client: AiTokenClient | None, budget_guard: BudgetGuardManager,
        shot_ids: list[str] | None = None, chapter_id: str | None = None, pilot_only: bool = False,
        override_draft: bool | None = None, force_reroll: bool = False, dry_run: bool = False,
        concurrency: int = 3, currency: str = "CNY", available_balance: float | None = None, poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        cancel_ev = self._cancel_events[project["project_id"]] = asyncio.Event()
        targets, prev_shot, shot_id_set = [], None, set(shot_ids) if shot_ids else None
        for ci, ch in enumerate(project.get("chapters") or []):
            if pilot_only and ci > 0:
                break
            if chapter_id and ch["chapter_id"] != chapter_id:
                for s in ch.get("shots") or []:
                    prev_shot = s
                continue
            for sh in ch.get("shots") or []:
                if shot_id_set is None or sh["shot_id"] in shot_id_set:
                    targets.append((sh, prev_shot))
                prev_shot = sh

        budget_lock, bal_tracker, sem = asyncio.Lock(), {"remaining": available_balance}, asyncio.Semaphore(max(1, int(concurrency)))
        done_evs = {sh["shot_id"]: asyncio.Event() for sh, _ in targets}
        target_ids = set(done_evs)

        async def _run_target(sh: dict[str, Any], psh: dict[str, Any] | None) -> dict[str, Any]:
            try:
                if sh.get("chain_from_previous_last_frame") and psh is not None and psh["shot_id"] in target_ids:
                    await done_evs[psh["shot_id"]].wait()
                async with sem:
                    return await self.execute_single_shot(
                        project=project, project_dir=pdir, shot=sh, previous_shot=psh, client=client,
                        budget_guard=budget_guard, currency=currency, available_balance=available_balance,
                        override_draft=override_draft, is_pilot=pilot_only, force_reroll=force_reroll,
                        dry_run=dry_run, poll_interval=poll_interval, budget_lock=budget_lock,
                        balance_tracker=bal_tracker, cancel_event=cancel_ev,
                    )
            finally:
                done_evs[sh["shot_id"]].set()

        if concurrency <= 1:
            results: list[dict[str, Any]] = []
            for sh, psh in targets:
                results.append(r := await _run_target(sh, psh))
                if r.get("status") in ("paused_budget", "cancelled"):
                    break
        else:
            results = list(await asyncio.gather(*(_run_target(sh, psh) for sh, psh in targets)))

        self.save_project(project, pdir)
        succeeded = sum(1 for r in results if r.get("status") in ("succeeded", "skipped_resumed", "dry_run_simulated"))
        return {
            "project_id": project["project_id"], "project_dir": str(pdir), "dry_run": dry_run,
            "executed": len(results), "succeeded": succeeded,
            "failed": sum(1 for r in results if r.get("status") == "failed"),
            "paused_budget": sum(1 for r in results if r.get("status") == "paused_budget"),
            "progress_pct": int(round(100 * succeeded / max(1, len(results)))) if results else 100,
            "results": results, "charged_amount": project["charged_amount"],
        }

    async def upgrade_draft_shot(
        self, *, project_id_or_dir: str | None, shot_id: str, client: AiTokenClient, budget_guard: BudgetGuardManager,
        target_resolution: str = "1080p", currency: str = "CNY", available_balance: float | None = None, poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        src_tk, _ = _active_take(shot)
        if src_tk is None:
            raise ValueError(f"镜头 {shot_id} 尚无可升级的样片 Take。")
        draft_tid = src_tk.get("task_id")
        if not draft_tid or not src_tk.get("is_draft"):
            raise ValueError(f"镜头 {shot_id} 当前选用的 Take #{src_tk.get('take_number')} 不是 480p 样片，无需直升。")

        est = budget_guard.estimate_shot_cost(shot, currency=currency, override_draft=False, override_resolution=target_resolution)
        allowed, reason = budget_guard.check_can_submit(
            available_balance=available_balance, project_spent=float(project.get("charged_amount") or 0.0),
            project_reserved=float(project.get("reserved_amount") or 0.0), project_budget=project.get("budget_limit"),
            estimated_next_cost=est, currency=currency, is_pilot=True,
        )
        if not allowed:
            return {"shot_id": shot_id, "status": "paused_budget", "cost_estimate": est, "reason": reason}

        payload = prepare_video_request_payload(
            prompt=src_tk.get("prompt_used") or compile_shot_prompt(shot),
            model=str(src_tk.get("model") or shot.get("model") or "seedance-2.5"),
            mode=str(shot.get("mode") or "text_to_video"), aspect_ratio=str(project.get("aspect_ratio") or "16:9"),
            duration=int(round(float(shot.get("duration") or 5.0))), resolution=target_resolution, draft=False, draft_task_id=str(draft_tid),
        )
        prev_status = shot.get("status", "succeeded")
        shot["attempts"] = int(shot.get("attempts") or 0) + 1
        idem = make_idempotency_key(project["project_id"], shot_id, shot["attempts"], suffix=f"upgrade-{target_resolution}")
        shot["status"], shot["progress"], shot["reserved_amount"] = "submitting", 10, est
        self.save_project(project, pdir)
        new_tid: str | None = None
        try:
            sub = await client.submit_video_generation(payload, idempotency_key=idem)
            new_tid = str(sub.get("id") or sub.get("task_id"))
            self._active_tasks.setdefault(project["project_id"], {})[shot_id] = new_tid
            shot["status"], shot["progress"] = "running", 30
            self.save_project(project, pdir)
            final = await client.poll_video_generation(
                new_tid, poll_interval=poll_interval, cancel_event=self._cancel_events.get(project["project_id"]),
            )
            tnum = len(shot.get("takes") or []) + 1
            dl = await client.download_task_outputs(final, dest_dir=pdir / "takes", stem=f"{shot_id}_take{tnum}_{target_resolution}")
            charged = round(float(final.get("charged_amount") or est), 4)
            new_tk = {
                "take_number": tnum, "task_id": new_tid, "kind": "ai_video", "model": payload["model"],
                "resolution": final.get("resolution") or target_resolution, "is_draft": False, "starred": False,
                "upgraded_from_take": src_tk.get("take_number"), "upgraded_from_task_id": draft_tid,
                "local_video_path": dl["local_video_path"], "local_last_frame_path": dl["local_last_frame_path"],
                "charged_amount": charged, "prompt_used": payload["prompt"], "created_at": _utc_now_iso(),
            }
            shot["takes"].append(new_tk)
            shot["active_take_index"], shot["draft"], shot["resolution"] = len(shot["takes"]) - 1, False, target_resolution
            shot["status"], shot["progress"], shot["reserved_amount"], shot["error"] = "succeeded", 100, 0.0, None
            append_ledger_entry(project, operation="draft_upgrade", model=payload["model"], amount=charged, currency=currency, shot_id=shot_id, take_number=tnum, resolution=str(new_tk["resolution"]), task_id=new_tid, note=f"Take #{src_tk.get('take_number')} 480p 原种子直升 {target_resolution}")
            self.save_project(project, pdir)
            return {"shot_id": shot_id, "status": "succeeded", "progress_pct": 100, "eta_sec": 0, "cost_estimate": charged, "take": new_tk}
        except asyncio.CancelledError:
            shot["status"], shot["reserved_amount"] = prev_status, 0.0
            if new_tid:
                try:
                    await client.cancel_video_generation(new_tid)
                except Exception:
                    pass
            self.save_project(project, pdir)
            raise
        except Exception as exc:
            shot["status"], shot["reserved_amount"], shot["error"] = "failed", 0.0, str(exc)
            self.save_project(project, pdir)
            raise
        finally:
            self._active_tasks.get(project["project_id"], {}).pop(shot_id, None)
