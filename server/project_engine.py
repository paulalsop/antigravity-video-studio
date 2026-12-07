"""Elastic Project -> Chapter[] -> Shot[] production state machine with Takes history,
atomic persistence, race-free concurrent budget reservation, cancellation, cost ledger & storyboard validation."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from aitoken_client import (
    AiTokenClient,
    compute_file_sha256,
    crop_image_for_aspect,
    make_idempotency_key,
    parse_aspect_ratio,
    prepare_video_request_payload,
)
from budget_guard import BudgetGuardManager
from composer import extract_last_frame
from errors import atomic_write_json, cleanup_stale_tmp_files
from motion_renderer import render_motion_card

logger = logging.getLogger("avt.project")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", (text or "project").strip()).strip("-").lower()
    cleaned = cleaned.strip(".")
    return cleaned[:48] or f"avt-{int(time.time())}"


def compile_shot_prompt(shot: dict[str, Any], anchors_by_id: dict[str, dict[str, Any]] | None = None) -> str:
    """Compile the 5-dimensional structured director prompt (or return raw Director override)."""
    override = (shot.get("custom_prompt_override") or "").strip()
    if override:
        return override

    parts: list[str] = []
    # Dimension 1: Anchors
    anchor_names: list[str] = []
    if anchors_by_id:
        for aid in shot.get("anchor_ids") or []:
            anc = anchors_by_id.get(aid)
            if anc:
                anchor_names.append(anc.get("name") or aid)
    if anchor_names:
        parts.append(f"主体保持参考图特征一致（{', '.join(anchor_names)}）。")

    # Dimension 2: Physical action evolution
    action = (shot.get("action_prompt") or shot.get("description") or "").strip()
    if action:
        parts.append(action)

    # Dimension 3: Style, camera & lighting capsules
    style_tags = [str(s).strip() for s in (shot.get("style_tags") or []) if str(s).strip()]
    camera = (shot.get("camera") or "").strip()
    lighting = (shot.get("lighting") or "").strip()
    visual_meta = [*style_tags]
    if camera:
        visual_meta.append(camera)
    if lighting:
        visual_meta.append(lighting)
    if visual_meta:
        parts.append("视觉与运镜：" + "，".join(visual_meta) + "。")

    # Dimension 4: Synced dialogue & SFX
    dialogue = (shot.get("dialogue") or "").strip()
    sfx = (shot.get("sfx_prompt") or "").strip()
    if dialogue:
        parts.append(f"人物清晰自然口播台词：「{dialogue}」。")
    if sfx:
        parts.append(f"环境音效与配乐：{sfx}。")

    # Dimension 5: Anti-garbled-text & clean frame lock
    if shot.get("no_embedded_text", True):
        parts.append("画面纯净无任何内嵌字幕、无屏幕乱码文字、无水印。")

    return " ".join(parts).strip() or "电影级高清流畅动态画面，主体清晰稳定，画面无文字无水印。"


def normalize_shot_dict(raw: dict[str, Any], *, chapter_id: str, index: int) -> dict[str, Any]:
    kind = "motion_card" if str(raw.get("kind") or "").lower() == "motion_card" else "ai_video"
    shot_id = str(raw.get("shot_id") or f"{chapter_id}_s{index:02d}")
    takes = list(raw.get("takes") or [])
    active_idx = int(raw.get("active_take_index", len(takes) - 1 if takes else -1))
    return {
        "shot_id": shot_id,
        "chapter_id": chapter_id,
        "index": index,
        "title": str(raw.get("title") or f"镜头 #{index:02d}"),
        "kind": kind,
        "duration": float(raw.get("duration") or (4.0 if kind == "motion_card" else 6.0)),
        "model": str(raw.get("model") or "seedance-2.5"),
        "mode": str(raw.get("mode") or "text_to_video"),
        "resolution": str(raw.get("resolution") or ("1080p" if kind == "motion_card" else "720p")),
        "draft": bool(raw.get("draft", False)) if kind == "ai_video" else False,
        "chain_from_previous_last_frame": bool(raw.get("chain_from_previous_last_frame", False)),
        "anchor_ids": list(raw.get("anchor_ids") or []),
        "voice_anchor_id": raw.get("voice_anchor_id"),
        "action_prompt": str(raw.get("action_prompt") or raw.get("description") or ""),
        "style_tags": list(raw.get("style_tags") or []),
        "camera": str(raw.get("camera") or ""),
        "lighting": str(raw.get("lighting") or ""),
        "dialogue": str(raw.get("dialogue") or ""),
        "sfx_prompt": str(raw.get("sfx_prompt") or ""),
        "no_embedded_text": bool(raw.get("no_embedded_text", True)),
        "custom_prompt_override": raw.get("custom_prompt_override"),
        "motion_template": str(raw.get("motion_template") or "formula_steps"),
        "motion_payload": dict(raw.get("motion_payload") or {}),
        "external_audio_path": raw.get("external_audio_path"),
        "status": str(raw.get("status") or "pending"),
        "progress": int(raw.get("progress") or 0),
        "error": raw.get("error"),
        "attempts": int(raw.get("attempts") or 0),
        "active_take_index": active_idx,
        "takes": takes,
    }


def append_ledger_entry(
    project: dict[str, Any],
    *,
    operation: str,
    model: str,
    amount: float,
    currency: str = "CNY",
    shot_id: str | None = None,
    take_number: int | None = None,
    resolution: str | None = None,
    is_draft: bool = False,
    simulated: bool = False,
    task_id: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Append an itemized cost ledger record onto the project."""
    entry = {
        "entry_id": f"led_{secrets.token_hex(5)}",
        "timestamp": _utc_now_iso(),
        "operation": operation,
        "shot_id": shot_id,
        "take_number": take_number,
        "model": model,
        "resolution": resolution,
        "is_draft": bool(is_draft),
        "simulated": bool(simulated),
        "currency": currency.upper(),
        "amount": round(float(amount), 4),
        "task_id": task_id,
        "note": note,
    }
    project.setdefault("cost_ledger", []).append(entry)
    return entry


def validate_storyboard(
    project: dict[str, Any],
    *,
    budget_guard: BudgetGuardManager,
    currency: str = "CNY",
    available_balance: float | None = None,
    models_catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pre-flight validator catching duration, aspect, audio-visual, chaining & budget issues before spend."""
    blocking_errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    chapters = project.get("chapters") or []
    anchors_by_id = {str(a.get("anchor_id")): a for a in project.get("anchors") or []}
    project_ar = str(project.get("aspect_ratio") or "16:9")
    rw, rh = parse_aspect_ratio(project_ar)
    target_ratio_val = rw / rh

    if not chapters:
        blocking_errors.append(
            {
                "code": "EMPTY_CHAPTERS",
                "shot_id": None,
                "message": "工程不包含任何章节（chapters 为空）。",
                "fix_hint": "请通过 avt_create_project 传入至少 1 个章节与镜头。",
            }
        )

    seen_shot_ids: set[str] = set()
    flat_shots: list[dict[str, Any]] = []

    for ch in chapters:
        ch_shots = ch.get("shots") or []
        if not ch_shots:
            warnings.append(
                {
                    "code": "EMPTY_CHAPTER",
                    "shot_id": None,
                    "message": f"章节 {ch.get('chapter_id')} 中没有镜头。",
                    "fix_hint": "为该章节添加镜头或移除空章节。",
                }
            )
        for sh in ch_shots:
            sid = str(sh.get("shot_id") or "")
            if sid in seen_shot_ids:
                blocking_errors.append(
                    {
                        "code": "DUPLICATE_SHOT_ID",
                        "shot_id": sid,
                        "message": f"存在重复的镜头 ID '{sid}'。",
                        "fix_hint": "确保全工程内每个 shot_id 全局唯一。",
                    }
                )
            seen_shot_ids.add(sid)
            flat_shots.append(sh)

    # Check anchor image aspect ratio consistency
    for aid, anc in anchors_by_id.items():
        if anc.get("asset_type", "image") == "image" and anc.get("local_path"):
            p = Path(str(anc["local_path"]))
            if p.exists() and anc.get("crop_mode") == "none":
                try:
                    with Image.open(p) as im:
                        aw, ah = im.size
                        src_r = aw / max(1, ah)
                        if abs(src_r - target_ratio_val) / target_ratio_val > 0.25:
                            warnings.append(
                                {
                                    "code": "ANCHOR_ASPECT_MISMATCH",
                                    "shot_id": None,
                                    "message": f"锚点图 '{anc.get('name', aid)}' ({aw}x{ah}) 与工程画幅 {project_ar} 差异较大且 crop_mode='none'。",
                                    "fix_hint": "建议在 avt_prepare_anchor 或工作台首帧裁切器中选择 crop 或 blur_pad，防止 Seedance adaptive 变形或裁边。",
                                }
                            )
                except Exception:
                    pass

    for idx, sh in enumerate(flat_shots):
        sid = str(sh.get("shot_id") or f"#{idx + 1}")
        kind = str(sh.get("kind") or "ai_video")
        dur = float(sh.get("duration") or 0.0)

        if dur <= 0:
            blocking_errors.append(
                {
                    "code": "INVALID_DURATION",
                    "shot_id": sid,
                    "message": f"镜头 {sid} 时长无效 ({dur}s)。",
                    "fix_hint": "设置合理的正数时长（AI 镜头推荐 4–12 秒，动效卡推荐 3–10 秒）。",
                }
            )
        elif kind == "ai_video" and (dur < 3.0 or dur > 15.0):
            warnings.append(
                {
                    "code": "AI_DURATION_OUT_OF_RANGE",
                    "shot_id": sid,
                    "message": f"AI 镜头 {sid} 时长为 {dur}s，超出 Seedance 常规推荐范围（4–12s）。",
                    "fix_hint": "将单镜时长调整为 4–12s，长场景建议拆分为多个连贯镜头并开启尾帧续接。",
                }
            )

        if kind == "ai_video":
            mode = str(sh.get("mode") or "text_to_video").lower()
            bound_aids = list(sh.get("anchor_ids") or [])
            has_visual_anchor = False
            has_audio_anchor = bool(sh.get("voice_anchor_id"))

            for aid in bound_aids:
                anc = anchors_by_id.get(aid)
                if not anc:
                    warnings.append(
                        {
                            "code": "UNKNOWN_ANCHOR_REF",
                            "shot_id": sid,
                            "message": f"镜头 {sid} 引用了尚未准备的锚点 ID '{aid}'。",
                            "fix_hint": "先调用 avt_prepare_anchor 创建对应锚点，或从 anchor_ids 移除无效 ID。",
                        }
                    )
                    continue
                if anc.get("asset_type") == "audio":
                    has_audio_anchor = True
                else:
                    has_visual_anchor = True

            if sh.get("chain_from_previous_last_frame"):
                if idx == 0:
                    warnings.append(
                        {
                            "code": "CHAIN_ON_FIRST_SHOT",
                            "shot_id": sid,
                            "message": f"第 1 个镜头 {sid} 开启了 chain_from_previous_last_frame，但没有上一镜可续接。",
                            "fix_hint": "关闭第 1 镜的 chain_from_previous_last_frame，或为其绑定首帧锚点图。",
                        }
                    )
                else:
                    has_visual_anchor = True

            # Critical upstream Seedance rule: reference_audio requires at least one visual reference
            if has_audio_anchor and not has_visual_anchor:
                blocking_errors.append(
                    {
                        "code": "REQUIRES_VISUAL_INPUT",
                        "shot_id": sid,
                        "message": f"镜头 {sid} 绑定了参考音频但缺少视觉参考图（Seedance 强制要求 requires_visual_input）。",
                        "fix_hint": "使用 avt_prepare_anchor 为该镜头绑定一张角色/虚拟形象图，避免提交时直接 422 报错。",
                    }
                )

            if mode in ("first_frame", "first_last_frame") and not has_visual_anchor:
                warnings.append(
                    {
                        "code": "MISSING_FIRST_FRAME_ANCHOR",
                        "shot_id": sid,
                        "message": f"镜头 {sid} 使用 mode='{mode}' 但未绑定首帧图锚点或开启上一镜尾帧续接。",
                        "fix_hint": "调用 avt_prepare_anchor 绑定首帧图，或将 mode 改为 text_to_video。",
                    }
                )

            if not (sh.get("action_prompt") or sh.get("custom_prompt_override")):
                warnings.append(
                    {
                        "code": "EMPTY_ACTION_PROMPT",
                        "shot_id": sid,
                        "message": f"镜头 {sid} 缺少画面动作描述（action_prompt）。",
                        "fix_hint": "补充具体物理动作、运镜与光影描述以降低抽卡废片率。",
                    }
                )

    est = budget_guard.estimate_project_cost(project, currency=currency, models_catalog=models_catalog)
    cfg = budget_guard.get_config()
    sym = est["currency_symbol"]

    if est["exceeds_project_budget"]:
        warnings.append(
            {
                "code": "EXCEEDS_PROJECT_BUDGET",
                "shot_id": None,
                "message": f"预估总费 {sym}{est['estimated_total_configured']:.2f} 超出工程预算上限 {sym}{est['project_budget_limit']:.2f}。",
                "fix_hint": f"可先用 draft=true 480p 样片模式（约 {sym}{est['estimated_all_draft_480p']:.2f}）或运行 $0 免费预演 avt_preview_animatic，亦可调高 budget_limit。",
            }
        )

    floor = cfg.floor_for_currency(currency)
    if available_balance is not None and floor is not None:
        projected_after = available_balance - est["estimated_total_configured"]
        if projected_after < floor:
            warnings.append(
                {
                    "code": "BELOW_BALANCE_FLOOR",
                    "shot_id": None,
                    "message": f"当前余额 {sym}{available_balance:.2f} 扣除全片预估 {sym}{est['estimated_total_configured']:.2f} 后将低于保底水位 {sym}{floor:.2f}。",
                    "fix_hint": "建议先跑首章试拍（pilot_only=true）或 480p 样片，确认后再决定是否充值或调整护栏。",
                }
            )

    if est["recommend_pilot_first"] and not project.get("pilot_approved"):
        warnings.append(
            {
                "code": "PILOT_GATE_ACTIVE",
                "shot_id": None,
                "message": "检测到多章节/长视频工程，首次批量拍摄请先使用 pilot_only=true 试拍第 1 章。",
                "fix_hint": "先调用 avt_run_shots(pilot_only=true)，待用户确认后再传 approve_pilot=true。",
            }
        )

    return {
        "valid": len(blocking_errors) == 0,
        "blocking_errors": blocking_errors,
        "warnings": warnings,
        "summary": {
            "chapters": len(chapters),
            "total_shots": len(flat_shots),
            "ai_shots": est["ai_shots_count"],
            "motion_card_shots": est["motion_card_shots_count"],
            "total_duration_seconds": est["total_duration_seconds"],
            "aspect_ratio": project_ar,
            "blocking_error_count": len(blocking_errors),
            "warning_count": len(warnings),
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
        self.default_projects_root = (
            Path(default_projects_root) if default_projects_root else (Path.home() / "avt-projects")
        )
        self._lock = threading.RLock()
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._active_tasks: dict[str, dict[str, str]] = {}  # project_id -> {shot_id: task_id}

    def _load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_index(self, entries: list[dict[str, Any]]) -> None:
        atomic_write_json(self.index_path, entries[:30])

    @staticmethod
    def _build_project_listing_entry(data: dict[str, Any], pdir: Path) -> dict[str, Any]:
        chapters = data.get("chapters") or []
        shot_count = sum(len(ch.get("shots") or []) for ch in chapters)
        succeeded_shots = sum(
            1
            for ch in chapters
            for sh in (ch.get("shots") or [])
            if sh.get("status") == "succeeded"
        )
        return {
            "project_id": str(data.get("project_id") or pdir.name),
            "slug": str(data.get("slug") or pdir.name),
            "title": str(data.get("title") or pdir.name),
            "track": str(data.get("track") or "education"),
            "aspect_ratio": str(data.get("aspect_ratio") or "16:9"),
            "shot_count": shot_count,
            "succeeded_shots": succeeded_shots,
            "updated_at": str(data.get("updated_at") or ""),
            "total_cost": round(float(data.get("charged_amount") or 0.0), 4),
            "project_dir": str(pdir.resolve()),
        }

    def register_in_index(self, project: dict[str, Any], project_dir: Path) -> None:
        with self._lock:
            entries = [e for e in self._load_index() if e.get("project_id") != project["project_id"]]
            entries.insert(0, self._build_project_listing_entry(project, project_dir))
            self._save_index(entries)

    def list_projects(
        self,
        *,
        scan_disk: bool = True,
        track: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """Return recent & discovered projects across the index and default projects root."""
        with self._lock:
            by_dir: dict[str, dict[str, Any]] = {}

            def _ingest(pdir: Path) -> None:
                pjson = pdir / "project.json"
                if not pjson.exists():
                    return
                resolved = str(pdir.resolve())
                if resolved in by_dir:
                    return
                try:
                    data = json.loads(pjson.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        by_dir[resolved] = self._build_project_listing_entry(data, pdir)
                except Exception:
                    return

            # 1. Registered index entries first
            for e in self._load_index():
                raw_dir = e.get("project_dir")
                if raw_dir:
                    _ingest(Path(raw_dir))

            # 2. Scan default_projects_root (and cwd/avt-projects when running with default root)
            if scan_disk:
                roots = [self.default_projects_root]
                if not self._has_custom_projects_root:
                    cwd_root = Path.cwd() / "avt-projects"
                    if cwd_root.resolve() != self.default_projects_root.resolve():
                        roots.append(cwd_root)
                for root in roots:
                    if root.exists() and root.is_dir():
                        for child in sorted(root.iterdir()):
                            if child.is_dir():
                                _ingest(child)

            results = list(by_dir.values())
            if track:
                results = [r for r in results if r.get("track") == track]
            results.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
            return results[: max(1, int(limit))]

    def resolve_project_dir(self, project_id_or_dir: str | None = None) -> Path:
        if project_id_or_dir:
            candidate = Path(project_id_or_dir)
            if (candidate / "project.json").exists():
                return candidate.resolve()
            if candidate.name == "project.json" and candidate.exists():
                return candidate.parent.resolve()
            for e in self.list_projects():
                if e["project_id"] == project_id_or_dir or e["slug"] == project_id_or_dir:
                    return Path(e["project_dir"]).resolve()
            raise FileNotFoundError(f"未找到工程 '{project_id_or_dir}'。")

        recent = self.list_projects()
        if not recent:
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
                sh["index"] = idx
                sh["chapter_id"] = ch_id
                idx += 1

    def create_or_update_project(
        self,
        *,
        title: str,
        track: str = "education",
        aspect_ratio: str = "16:9",
        resolution: str = "1080p",
        budget_limit: float | None = None,
        chapters: list[dict[str, Any]] | None = None,
        anchors: list[dict[str, Any]] | None = None,
        slug: str | None = None,
        projects_root: Path | None = None,
        project_id: str | None = None,
    ) -> tuple[dict[str, Any], Path]:
        root = (Path(projects_root) if projects_root else self.default_projects_root).resolve()
        proj_slug = slugify(slug or title)
        pid = project_id or proj_slug
        pdir = (root / proj_slug).resolve()
        if not pdir.is_relative_to(root):
            raise ValueError("Invalid project slug escaping projects root.")

        existing: dict[str, Any] = {}
        existing_shots_by_id: dict[str, dict[str, Any]] = {}
        if (pdir / "project.json").exists():
            try:
                existing = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
                for ch in existing.get("chapters") or []:
                    for sh in ch.get("shots") or []:
                        existing_shots_by_id[str(sh.get("shot_id"))] = sh
            except Exception:
                existing = {}

        norm_chapters: list[dict[str, Any]] = []
        raw_chapters = chapters if chapters is not None else existing.get("chapters") or []
        global_shot_idx = 1
        for ci, raw_ch in enumerate(raw_chapters, start=1):
            ch_id = str(raw_ch.get("chapter_id") or f"ch{ci:02d}")
            ch_title = str(raw_ch.get("title") or f"第 {ci} 章")
            norm_shots = []
            for raw_sh in raw_ch.get("shots") or []:
                sh_norm = normalize_shot_dict(raw_sh, chapter_id=ch_id, index=global_shot_idx)
                # Preserve existing takes/status if updating storyboard without explicitly resetting takes
                prev = existing_shots_by_id.get(sh_norm["shot_id"])
                if prev and not raw_sh.get("takes") and prev.get("takes"):
                    sh_norm["takes"] = prev["takes"]
                    sh_norm["active_take_index"] = prev.get("active_take_index", len(prev["takes"]) - 1)
                    sh_norm["status"] = prev.get("status", sh_norm["status"])
                    sh_norm["attempts"] = prev.get("attempts", sh_norm["attempts"])
                norm_shots.append(sh_norm)
                global_shot_idx += 1
            norm_chapters.append({"chapter_id": ch_id, "title": ch_title, "shots": norm_shots})

        project: dict[str, Any] = {
            "project_id": existing.get("project_id") or pid,
            "slug": proj_slug,
            "title": title,
            "track": track if track in ("education", "ecommerce", "game_cg") else "education",
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "budget_limit": budget_limit if budget_limit is not None else existing.get("budget_limit"),
            "pilot_approved": bool(existing.get("pilot_approved", False)),
            "anchors": anchors if anchors is not None else list(existing.get("anchors") or []),
            "chapters": norm_chapters,
            "deliverables": existing.get("deliverables") or {},
            "cost_ledger": list(existing.get("cost_ledger") or []),
            "charged_amount": float(existing.get("charged_amount") or 0.0),
            "reserved_amount": float(existing.get("reserved_amount") or 0.0),
            "created_at": existing.get("created_at") or _utc_now_iso(),
            "updated_at": _utc_now_iso(),
        }
        self.save_project(project, pdir)
        return project, pdir

    def find_shot(self, project: dict[str, Any], shot_id: str) -> tuple[dict[str, Any], dict[str, Any], int]:
        for ch in project.get("chapters") or []:
            for idx, sh in enumerate(ch.get("shots") or []):
                if sh["shot_id"] == shot_id:
                    return ch, sh, idx
        raise KeyError(f"未在工程中找到镜头 '{shot_id}'。")

    def find_previous_shot(self, project: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
        """Find the immediately preceding shot across chapters (handles cross-chapter chaining!)."""
        prev: dict[str, Any] | None = None
        for ch in project.get("chapters") or []:
            for sh in ch.get("shots") or []:
                if sh["shot_id"] == shot_id:
                    return prev
                prev = sh
        return None

    def find_next_shot(self, project: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
        found = False
        for ch in project.get("chapters") or []:
            for sh in ch.get("shots") or []:
                if found:
                    return sh
                if sh["shot_id"] == shot_id:
                    found = True
        return None

    def add_or_update_anchor(self, project_id_or_dir: str | None, anchor: dict[str, Any]) -> tuple[dict[str, Any], Path]:
        project, pdir = self.load_project(project_id_or_dir)
        anchors = project.setdefault("anchors", [])
        aid = anchor["anchor_id"]
        replaced = False
        for i, item in enumerate(anchors):
            if item.get("anchor_id") == aid:
                anchors[i] = anchor
                replaced = True
                break
        if not replaced:
            anchors.append(anchor)
        self.save_project(project, pdir)
        return project, pdir

    def select_take(self, project_id_or_dir: str | None, shot_id: str, take_number: int) -> dict[str, Any]:
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        for idx, tk in enumerate(shot.get("takes") or []):
            if int(tk.get("take_number", idx + 1)) == int(take_number):
                shot["active_take_index"] = idx
                self.save_project(project, pdir)
                return shot
        raise ValueError(f"镜头 {shot_id} 不存在 Take #{take_number}。")

    def toggle_take_star(self, project_id_or_dir: str | None, shot_id: str, take_number: int) -> dict[str, Any]:
        """Star/lock (or unstar) a specific Take in a shot's version history."""
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        for idx, tk in enumerate(shot.get("takes") or []):
            if int(tk.get("take_number", idx + 1)) == int(take_number):
                new_state = not bool(tk.get("starred", False))
                tk["starred"] = new_state
                if new_state:
                    shot["active_take_index"] = idx
                self.save_project(project, pdir)
                return shot
        raise ValueError(f"镜头 {shot_id} 不存在 Take #{take_number}。")

    def reorder_shots(
        self,
        project_id_or_dir: str | None,
        *,
        chapter_id: str | None = None,
        ordered_shot_ids: list[str] | None = None,
        move_shot_id: str | None = None,
        direction: str | None = None,
    ) -> tuple[dict[str, Any], Path]:
        """Reorder shots inside a chapter by explicit ID list OR move a single shot up/down."""
        project, pdir = self.load_project(project_id_or_dir)
        if move_shot_id and direction in ("up", "down"):
            ch, _, idx = self.find_shot(project, move_shot_id)
            shots = ch["shots"]
            swap_idx = idx - 1 if direction == "up" else idx + 1
            if 0 <= swap_idx < len(shots):
                shots[idx], shots[swap_idx] = shots[swap_idx], shots[idx]
        elif chapter_id and ordered_shot_ids:
            ch = next((c for c in project.get("chapters") or [] if c["chapter_id"] == chapter_id), None)
            if not ch:
                raise KeyError(f"未在工程中找到章节 '{chapter_id}'。")
            by_id = {s["shot_id"]: s for s in ch.get("shots") or []}
            seen: set[str] = set()
            reordered = []
            for sid in ordered_shot_ids:
                if sid in by_id and sid not in seen:
                    reordered.append(by_id[sid])
                    seen.add(sid)
            for s in ch.get("shots") or []:
                if s["shot_id"] not in seen:
                    reordered.append(s)
            ch["shots"] = reordered
        else:
            raise ValueError("请提供 (chapter_id + ordered_shot_ids) 或 (move_shot_id + direction='up'|'down')。")

        self._reindex_shots(project)
        self.save_project(project, pdir)
        return project, pdir

    def chain_last_frame_to_next(self, project_id_or_dir: str | None, shot_id: str) -> dict[str, Any]:
        """Extract the tail frame of `shot_id` and bind it as first-frame anchor for the immediately following shot."""
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        next_shot = self.find_next_shot(project, shot_id)
        if next_shot is None:
            raise ValueError(f"镜头 {shot_id} 已是最后一个镜头，没有下一镜可供尾帧续接。")

        takes = shot.get("takes") or []
        idx = int(shot.get("active_take_index", len(takes) - 1))
        if not takes or not (0 <= idx < len(takes)):
            raise ValueError(f"镜头 {shot_id} 尚未生成任何 Take，无法提取尾帧。")
        active_take = takes[idx]

        lf_path_str = active_take.get("local_last_frame_path")
        lf_path = Path(lf_path_str) if lf_path_str else None
        if not lf_path or not lf_path.exists():
            vp_str = active_take.get("local_video_path")
            if not vp_str or not Path(vp_str).exists():
                raise FileNotFoundError(f"镜头 {shot_id} 缺少本地视频文件，无法提取尾帧。")
            extracted = pdir / "assets" / f"{shot_id}_take{active_take.get('take_number', idx + 1)}_last_frame.png"
            extract_last_frame(Path(vp_str), extracted)
            active_take["local_last_frame_path"] = str(extracted.resolve())
            lf_path = extracted

        adapted = crop_image_for_aspect(
            lf_path,
            str(project.get("aspect_ratio") or "16:9"),
            mode="crop",
            output_path=pdir / "assets" / f"{next_shot['shot_id']}_from_{shot_id}_first.png",
        )
        anchor_id = f"tail_{shot_id}"
        anchor = {
            "anchor_id": anchor_id,
            "name": f"#{shot['index']:02d} 尾帧续接",
            "asset_type": "image",
            "local_path": str(adapted.resolve()),
            "sha256": compute_file_sha256(adapted),
            "asset_id": None,
            "crop_mode": "crop",
            "aspect_ratio": project.get("aspect_ratio", "16:9"),
            "status": "local_ready",
        }
        anchors = project.setdefault("anchors", [])
        anchors[:] = [a for a in anchors if a.get("anchor_id") != anchor_id]
        anchors.append(anchor)

        next_shot["chain_from_previous_last_frame"] = True
        if next_shot.get("kind") == "ai_video":
            next_shot["mode"] = "first_frame"
        if anchor_id not in (next_shot.get("anchor_ids") or []):
            next_shot.setdefault("anchor_ids", []).insert(0, anchor_id)

        self.save_project(project, pdir)
        return {
            "source_shot_id": shot_id,
            "target_shot_id": next_shot["shot_id"],
            "anchor": anchor,
            "last_frame_path": str(adapted.resolve()),
        }

    def update_shot_5d(self, project_id_or_dir: str | None, shot_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        """Update 5D structured prompt fields (including synced dialogue/subtitles) without losing takes."""
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        allowed = {
            "title",
            "duration",
            "model",
            "mode",
            "resolution",
            "draft",
            "anchor_ids",
            "voice_anchor_id",
            "action_prompt",
            "style_tags",
            "camera",
            "lighting",
            "dialogue",
            "sfx_prompt",
            "no_embedded_text",
            "custom_prompt_override",
            "motion_template",
            "motion_payload",
            "chain_from_previous_last_frame",
        }
        for k, v in updates.items():
            if k in allowed:
                shot[k] = v
        self.save_project(project, pdir)
        return shot

    def _recalculate_spend(self, project: dict[str, Any]) -> None:
        charged = 0.0
        reserved = 0.0
        for ch in project.get("chapters") or []:
            for sh in ch.get("shots") or []:
                for tk in sh.get("takes") or []:
                    charged += float(tk.get("charged_amount") or 0.0)
                if sh.get("status") in ("submitting", "running"):
                    reserved += float(sh.get("reserved_amount") or 0.0)
        # Also include real image anchor costs tracked in ledger
        for entry in project.get("cost_ledger") or []:
            if entry.get("operation") == "image_anchor" and not entry.get("simulated"):
                charged += float(entry.get("amount") or 0.0)
        project["charged_amount"] = round(charged, 4)
        project["reserved_amount"] = round(reserved, 4)

    async def cancel_project_run(
        self,
        project_id_or_dir: str | None,
        *,
        client: AiTokenClient | None = None,
    ) -> dict[str, Any]:
        """Signal cooperative cancellation for an in-flight batch run, release reservations & clean tmp files."""
        project, pdir = self.load_project(project_id_or_dir)
        pid = project["project_id"]
        ev = self._cancel_events.get(pid)
        if ev is not None:
            ev.set()

        cancelled_shots: list[str] = []
        upstream_cancels: list[dict[str, Any]] = []
        active_map = dict(self._active_tasks.get(pid) or {})

        for ch in project.get("chapters") or []:
            for sh in ch.get("shots") or []:
                if sh.get("status") in ("submitting", "running", "queued"):
                    sh["status"] = "cancelled"
                    sh["reserved_amount"] = 0.0
                    sh["error"] = "任务已取消（已完成镜头断点已保留）"
                    cancelled_shots.append(sh["shot_id"])
                    tid = active_map.get(sh["shot_id"])
                    if tid and client is not None:
                        upstream_cancels.append(await client.cancel_video_generation(tid))

        removed_tmp = cleanup_stale_tmp_files(pdir)
        self.save_project(project, pdir)
        return {
            "project_id": pid,
            "cancelled_shots": cancelled_shots,
            "upstream_cancels": upstream_cancels,
            "cleaned_tmp_files": len(removed_tmp),
        }

    async def execute_single_shot(
        self,
        *,
        project: dict[str, Any],
        project_dir: Path,
        shot: dict[str, Any],
        previous_shot: dict[str, Any] | None,
        client: AiTokenClient | None,
        budget_guard: BudgetGuardManager,
        currency: str = "CNY",
        available_balance: float | None = None,
        override_draft: bool | None = None,
        is_pilot: bool = False,
        force_reroll: bool = False,
        dry_run: bool = False,
        poll_interval: float = 2.0,
        budget_lock: asyncio.Lock | None = None,
        balance_tracker: dict[str, float | None] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        """Execute a single shot (motion_card locally or ai_video via aitoken) with race-free budget & cancellation."""
        takes_dir = project_dir / "takes"
        takes_dir.mkdir(parents=True, exist_ok=True)
        anchors_by_id = {a["anchor_id"]: a for a in project.get("anchors") or []}

        if cancel_event is not None and cancel_event.is_set():
            return {"shot_id": shot["shot_id"], "status": "cancelled", "progress_pct": 0}

        # Skip already-succeeded shots when resuming unless force_reroll=True
        if not force_reroll and not dry_run and shot.get("status") == "succeeded":
            active_idx = int(shot.get("active_take_index", -1))
            takes = shot.get("takes") or []
            if 0 <= active_idx < len(takes):
                vp = takes[active_idx].get("local_video_path")
                if vp and Path(vp).exists() and Path(vp).stat().st_size > 0:
                    return {
                        "shot_id": shot["shot_id"],
                        "status": "skipped_resumed",
                        "progress_pct": 100,
                        "eta_sec": 0,
                        "take": takes[active_idx],
                    }

        take_num = len(shot.get("takes") or []) + 1

        # Path A: Pure-code motion card (zero API cost!)
        if shot["kind"] == "motion_card":
            shot["status"] = "running"
            shot["progress"] = 25
            out_mp4 = takes_dir / f"{shot['shot_id']}_take{take_num}_motion.mp4"
            payload = dict(shot.get("motion_payload") or {})
            payload.setdefault("title", shot.get("title") or "")
            if shot.get("dialogue") and "dialogue" not in payload:
                payload["dialogue"] = shot["dialogue"]
            if not payload.get("image_path") and shot.get("anchor_ids"):
                anc = anchors_by_id.get(shot["anchor_ids"][0])
                if anc and anc.get("local_path"):
                    payload["image_path"] = anc["local_path"]

            try:
                res = await asyncio.to_thread(
                    render_motion_card,
                    template=shot.get("motion_template", "formula_steps"),
                    payload=payload,
                    output_path=out_mp4,
                    duration=float(shot.get("duration") or 4.0),
                    aspect_ratio=str(project.get("aspect_ratio") or "16:9"),
                    resolution=str(project.get("resolution") or "1080p"),
                    fps=60,
                )
            except asyncio.CancelledError:
                shot["status"] = "cancelled"
                self.save_project(project, project_dir)
                raise

            take = {
                "take_number": take_num,
                "task_id": None,
                "kind": "motion_card",
                "template": res["template"],
                "resolution": f"{res['width']}x{res['height']}",
                "is_draft": False,
                "starred": False,
                "local_video_path": res["output_path"],
                "local_last_frame_path": None,
                "charged_amount": 0.0,
                "prompt_used": json.dumps(payload, ensure_ascii=False),
                "created_at": _utc_now_iso(),
            }
            shot.setdefault("takes", []).append(take)
            shot["active_take_index"] = len(shot["takes"]) - 1
            shot["status"] = "succeeded"
            shot["progress"] = 100
            shot["error"] = None
            append_ledger_entry(
                project,
                operation="motion_card",
                model=f"code:{res['template']}",
                amount=0.0,
                currency=currency,
                shot_id=shot["shot_id"],
                take_number=take_num,
                resolution=take["resolution"],
                is_draft=False,
                simulated=False,
                note="纯代码 60fps 动效卡渲染（¥0.00）",
            )
            self.save_project(project, project_dir)
            return {
                "shot_id": shot["shot_id"],
                "status": "succeeded",
                "progress_pct": 100,
                "eta_sec": 0,
                "cost_estimate": 0.0,
                "take": take,
            }

        # Path B: Zero-cost Dry-Run Simulation for AI Video Shot
        eff_draft = bool(shot.get("draft")) if override_draft is None else bool(override_draft)
        est_cost = budget_guard.estimate_shot_cost(shot, currency=currency, override_draft=eff_draft)

        if dry_run:
            compiled = compile_shot_prompt(shot, anchors_by_id)
            append_ledger_entry(
                project,
                operation="animatic_dry_run",
                model=str(shot.get("model") or "seedance-2.5"),
                amount=0.0,
                currency=currency,
                shot_id=shot["shot_id"],
                resolution="480p" if eff_draft else str(shot.get("resolution") or "720p"),
                is_draft=eff_draft,
                simulated=True,
                note=f"干跑模拟预估花费 {est_cost:.2f}（未真实扣费）",
            )
            self.save_project(project, project_dir)
            return {
                "shot_id": shot["shot_id"],
                "status": "dry_run_simulated",
                "progress_pct": 100,
                "eta_sec": 0,
                "cost_estimate": est_cost,
                "would_use_model": shot.get("model") or "seedance-2.5",
                "would_use_draft": eff_draft,
                "compiled_prompt_preview": compiled[:200],
            }

        # Path C: Paid AI video shot via aitoken.tools
        if client is None:
            raise RuntimeError("AiTokenClient is required to execute ai_video shots.")

        total_chapters = len(project.get("chapters") or [])
        total_ai_shots = sum(
            1 for ch in project.get("chapters") or [] for s in ch.get("shots") or [] if s.get("kind") == "ai_video"
        )

        # Atomic serialized budget check & reservation BEFORE any async upload/submit!
        async def _reserve_budget() -> tuple[bool, str | None]:
            self._recalculate_spend(project)
            cur_bal = balance_tracker["remaining"] if balance_tracker is not None else available_balance
            allowed, block_reason = budget_guard.check_can_submit(
                available_balance=cur_bal,
                project_spent=float(project.get("charged_amount") or 0.0),
                project_reserved=float(project.get("reserved_amount") or 0.0),
                project_budget=project.get("budget_limit"),
                estimated_next_cost=est_cost,
                currency=currency,
                is_pilot=is_pilot,
                pilot_approved=bool(project.get("pilot_approved", False)),
                total_chapters=total_chapters,
                total_ai_shots=total_ai_shots,
            )
            if not allowed:
                shot["status"] = "paused_budget"
                shot["error"] = block_reason
                self.save_project(project, project_dir)
                return False, block_reason
            shot["status"] = "submitting"
            shot["progress"] = 5
            shot["reserved_amount"] = est_cost
            if balance_tracker is not None and balance_tracker["remaining"] is not None:
                balance_tracker["remaining"] = round(balance_tracker["remaining"] - est_cost, 4)
            self.save_project(project, project_dir)
            return True, None

        if budget_lock is not None:
            async with budget_lock:
                ok_res, block_reason = await _reserve_budget()
        else:
            ok_res, block_reason = await _reserve_budget()

        if not ok_res:
            return {
                "shot_id": shot["shot_id"],
                "status": "paused_budget",
                "progress_pct": 0,
                "cost_estimate": est_cost,
                "reason": block_reason,
            }

        task_id: str | None = None
        reserved_released = False

        async def _release_reservation(actual_spent: float = 0.0) -> None:
            nonlocal reserved_released
            if reserved_released:
                return
            reserved_released = True
            shot["reserved_amount"] = 0.0
            if balance_tracker is not None and balance_tracker["remaining"] is not None:
                # Refund reservation diff (if failed: refund full est_cost; if succeeded: reconcile actual)
                diff = est_cost - actual_spent
                balance_tracker["remaining"] = round(balance_tracker["remaining"] + diff, 4)

        try:
            # Resolve first_frame / reference inputs
            first_frame_asset_id: str | None = None
            ref_image_ids: list[str] = []
            ref_audio_id: str | None = None
            mode = str(shot.get("mode") or "text_to_video")

            # Seamless continuation from previous shot's last_frame_url (with FFmpeg fallback extraction!)
            if shot.get("chain_from_previous_last_frame") and previous_shot is not None:
                prev_takes = previous_shot.get("takes") or []
                pidx = int(previous_shot.get("active_take_index", len(prev_takes) - 1))
                if 0 <= pidx < len(prev_takes):
                    lf_path_str = prev_takes[pidx].get("local_last_frame_path")
                    lf_path = Path(lf_path_str) if lf_path_str else None
                    if (not lf_path or not lf_path.exists()) and prev_takes[pidx].get("local_video_path"):
                        prev_vp = Path(prev_takes[pidx]["local_video_path"])
                        if prev_vp.exists():
                            extracted = project_dir / "assets" / f"{previous_shot['shot_id']}_extracted_last.png"
                            await asyncio.to_thread(extract_last_frame, prev_vp, extracted)
                            prev_takes[pidx]["local_last_frame_path"] = str(extracted.resolve())
                            lf_path = extracted
                    if lf_path and lf_path.exists():
                        cropped = crop_image_for_aspect(
                            lf_path,
                            str(project.get("aspect_ratio") or "16:9"),
                            mode="crop",
                            output_path=project_dir / "assets" / f"{shot['shot_id']}_chained_first.png",
                        )
                        uploaded = await client.upload_and_register_asset(cropped, asset_type="image")
                        first_frame_asset_id = uploaded["asset_id"]
                        mode = "first_frame"

            for aid in shot.get("anchor_ids") or []:
                anc = anchors_by_id.get(aid)
                if not anc:
                    continue
                atype = anc.get("asset_type", "image")
                asset_id = anc.get("asset_id")
                if not asset_id and anc.get("local_path") and Path(anc["local_path"]).exists():
                    src_p = Path(anc["local_path"])
                    if atype == "image" and mode in ("first_frame", "first_last_frame") and first_frame_asset_id is None:
                        src_p = crop_image_for_aspect(
                            src_p,
                            str(project.get("aspect_ratio") or "16:9"),
                            mode=anc.get("crop_mode", "crop"),
                            output_path=project_dir / "assets" / f"{aid}_adapted.png",
                        )
                    up = await client.upload_and_register_asset(src_p, asset_type=atype)
                    asset_id = up["asset_id"]
                    anc["asset_id"] = asset_id
                    anc["sha256"] = up.get("sha256")
                    anc["status"] = "available"
                if asset_id:
                    if atype == "audio":
                        ref_audio_id = asset_id
                    elif mode in ("first_frame", "first_last_frame") and first_frame_asset_id is None:
                        first_frame_asset_id = asset_id
                    else:
                        ref_image_ids.append(asset_id)

            if shot.get("voice_anchor_id") and not ref_audio_id:
                v_anc = anchors_by_id.get(shot["voice_anchor_id"])
                if v_anc and v_anc.get("asset_id"):
                    ref_audio_id = v_anc["asset_id"]

            compiled_prompt = compile_shot_prompt(shot, anchors_by_id)
            payload = prepare_video_request_payload(
                prompt=compiled_prompt,
                model=str(shot.get("model") or "seedance-2.5"),
                mode=mode,
                aspect_ratio=str(project.get("aspect_ratio") or "16:9"),
                duration=int(round(float(shot.get("duration") or 5.0))),
                resolution=str(shot.get("resolution") or "720p"),
                draft=eff_draft,
                first_frame_asset_id=first_frame_asset_id,
                reference_image_asset_ids=ref_image_ids or None,
                reference_audio_asset_id=ref_audio_id,
                generate_audio=True,
            )

            shot["attempts"] = int(shot.get("attempts") or 0) + 1
            idem_key = make_idempotency_key(
                project["project_id"],
                shot["shot_id"],
                shot["attempts"],
                suffix="draft" if eff_draft else "prod",
            )
            shot["progress"] = 10
            self.save_project(project, project_dir)

            submit_resp = await client.submit_video_generation(payload, idempotency_key=idem_key)
            task_id = str(submit_resp.get("id") or submit_resp.get("task_id"))
            self._active_tasks.setdefault(project["project_id"], {})[shot["shot_id"]] = task_id
            shot["status"] = "running"
            shot["progress"] = 25
            self.save_project(project, project_dir)

            def _on_prog(data: dict[str, Any]) -> None:
                pct = data.get("progress_pct") if data.get("progress_pct") is not None else data.get("progress")
                if pct is not None:
                    shot["progress"] = int(pct)
                elif data.get("phase") == "submitting":
                    shot["status"] = "submitting"
                else:
                    shot["status"] = "running"

            final_data = await client.poll_video_generation(
                task_id,
                poll_interval=poll_interval,
                cancel_event=cancel_event,
                on_progress=_on_prog,
            )
            dl = await client.download_task_outputs(
                final_data,
                dest_dir=takes_dir,
                stem=f"{shot['shot_id']}_take{take_num}",
            )
            charged = float(final_data.get("charged_amount") or est_cost)
            take = {
                "take_number": take_num,
                "task_id": task_id,
                "kind": "ai_video",
                "model": payload["model"],
                "resolution": final_data.get("resolution") or payload["resolution"],
                "is_draft": eff_draft,
                "starred": False,
                "local_video_path": dl["local_video_path"],
                "local_last_frame_path": dl["local_last_frame_path"],
                "charged_amount": round(charged, 4),
                "prompt_used": compiled_prompt,
                "created_at": _utc_now_iso(),
            }
            shot.setdefault("takes", []).append(take)
            shot["active_take_index"] = len(shot["takes"]) - 1
            shot["status"] = "succeeded"
            shot["progress"] = 100
            shot["error"] = None
            await _release_reservation(actual_spent=charged)
            append_ledger_entry(
                project,
                operation="ai_video",
                model=payload["model"],
                amount=charged,
                currency=currency,
                shot_id=shot["shot_id"],
                take_number=take_num,
                resolution=str(take["resolution"]),
                is_draft=eff_draft,
                simulated=False,
                task_id=task_id,
                note="480p 样片试拍" if eff_draft else "成片镜头生成",
            )
            self.save_project(project, project_dir)
            return {
                "shot_id": shot["shot_id"],
                "status": "succeeded",
                "progress_pct": 100,
                "eta_sec": 0,
                "cost_estimate": round(charged, 4),
                "take": take,
            }
        except asyncio.CancelledError:
            shot["status"] = "cancelled"
            shot["error"] = "任务已取消"
            await _release_reservation(actual_spent=0.0)
            if task_id and client is not None:
                try:
                    await client.cancel_video_generation(task_id)
                except Exception:
                    pass
            cleanup_stale_tmp_files(takes_dir)
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "cancelled", "progress_pct": shot.get("progress", 0)}
        except Exception as exc:
            shot["status"] = "failed"
            shot["error"] = str(exc)
            await _release_reservation(actual_spent=0.0)
            self.save_project(project, project_dir)
            return {
                "shot_id": shot["shot_id"],
                "status": "failed",
                "progress_pct": shot.get("progress", 0),
                "cost_estimate": est_cost,
                "error": str(exc),
            }
        finally:
            self._active_tasks.get(project["project_id"], {}).pop(shot["shot_id"], None)

    async def run_shots(
        self,
        *,
        project_id_or_dir: str | None,
        client: AiTokenClient | None,
        budget_guard: BudgetGuardManager,
        shot_ids: list[str] | None = None,
        chapter_id: str | None = None,
        pilot_only: bool = False,
        override_draft: bool | None = None,
        force_reroll: bool = False,
        dry_run: bool = False,
        concurrency: int = 3,
        currency: str = "CNY",
        available_balance: float | None = None,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Run selected shots/chapters/project with resumability, race-free budget reservation, chaining & cancellation."""
        project, pdir = self.load_project(project_id_or_dir)
        pid = project["project_id"]

        # Fresh cancellation event for this run
        cancel_event = asyncio.Event()
        self._cancel_events[pid] = cancel_event

        targets: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        chapters = project.get("chapters") or []
        prev_shot: dict[str, Any] | None = None

        shot_id_set = set(shot_ids) if shot_ids else None
        for ci, ch in enumerate(chapters):
            if pilot_only and ci > 0:
                break
            if chapter_id and ch["chapter_id"] != chapter_id:
                for s in ch.get("shots") or []:
                    prev_shot = s
                continue
            for sh in ch.get("shots") or []:
                if shot_id_set is not None and sh["shot_id"] not in shot_id_set:
                    prev_shot = sh
                    continue
                targets.append((sh, prev_shot))
                prev_shot = sh

        # Dependency-aware execution: chained shots wait on their predecessor, independent shots run concurrently
        budget_lock = asyncio.Lock()
        balance_tracker: dict[str, float | None] = {"remaining": available_balance}
        sem = asyncio.Semaphore(max(1, int(concurrency)))
        done_events: dict[str, asyncio.Event] = {sh["shot_id"]: asyncio.Event() for sh, _ in targets}
        target_ids = set(done_events.keys())

        async def _run_target(sh: dict[str, Any], psh: dict[str, Any] | None) -> dict[str, Any]:
            try:
                # If chained from a predecessor inside the same batch, wait for predecessor to finish first
                if sh.get("chain_from_previous_last_frame") and psh is not None and psh["shot_id"] in target_ids:
                    await done_events[psh["shot_id"]].wait()
                async with sem:
                    return await self.execute_single_shot(
                        project=project,
                        project_dir=pdir,
                        shot=sh,
                        previous_shot=psh,
                        client=client,
                        budget_guard=budget_guard,
                        currency=currency,
                        available_balance=available_balance,
                        override_draft=override_draft,
                        is_pilot=pilot_only,
                        force_reroll=force_reroll,
                        dry_run=dry_run,
                        poll_interval=poll_interval,
                        budget_lock=budget_lock,
                        balance_tracker=balance_tracker,
                        cancel_event=cancel_event,
                    )
            finally:
                done_events[sh["shot_id"]].set()

        if concurrency <= 1:
            results: list[dict[str, Any]] = []
            for sh, psh in targets:
                r = await _run_target(sh, psh)
                results.append(r)
                if r.get("status") in ("paused_budget", "cancelled"):
                    break
        else:
            results = list(await asyncio.gather(*(_run_target(sh, psh) for sh, psh in targets)))

        self.save_project(project, pdir)
        succeeded = sum(1 for r in results if r.get("status") in ("succeeded", "skipped_resumed", "dry_run_simulated"))
        failed = sum(1 for r in results if r.get("status") == "failed")
        paused = sum(1 for r in results if r.get("status") == "paused_budget")
        return {
            "project_id": project["project_id"],
            "project_dir": str(pdir),
            "dry_run": dry_run,
            "executed": len(results),
            "succeeded": succeeded,
            "failed": failed,
            "paused_budget": paused,
            "progress_pct": int(round(100 * succeeded / max(1, len(results)))) if results else 100,
            "results": results,
            "charged_amount": project["charged_amount"],
        }

    async def upgrade_draft_shot(
        self,
        *,
        project_id_or_dir: str | None,
        shot_id: str,
        client: AiTokenClient,
        budget_guard: BudgetGuardManager,
        target_resolution: str = "1080p",
        currency: str = "CNY",
        available_balance: float | None = None,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Upgrade a confirmed 480p Seedance draft take to 1080p using its draft_task_id (crash-safe & ledger-logged)."""
        project, pdir = self.load_project(project_id_or_dir)
        _, shot, _ = self.find_shot(project, shot_id)
        takes = shot.get("takes") or []
        idx = int(shot.get("active_take_index", len(takes) - 1))
        if not takes or not (0 <= idx < len(takes)):
            raise ValueError(f"镜头 {shot_id} 尚无可升级的样片 Take。")
        src_take = takes[idx]
        draft_task_id = src_take.get("task_id")
        if not draft_task_id or not src_take.get("is_draft"):
            raise ValueError(f"镜头 {shot_id} 当前选用的 Take #{src_take.get('take_number')} 不是 480p 样片，无需直升。")

        est_cost = budget_guard.estimate_shot_cost(
            shot,
            currency=currency,
            override_draft=False,
            override_resolution=target_resolution,
        )
        allowed, reason = budget_guard.check_can_submit(
            available_balance=available_balance,
            project_spent=float(project.get("charged_amount") or 0.0),
            project_reserved=float(project.get("reserved_amount") or 0.0),
            project_budget=project.get("budget_limit"),
            estimated_next_cost=est_cost,
            currency=currency,
            is_pilot=True,
        )
        if not allowed:
            return {"shot_id": shot_id, "status": "paused_budget", "cost_estimate": est_cost, "reason": reason}

        payload = prepare_video_request_payload(
            prompt=src_take.get("prompt_used") or compile_shot_prompt(shot),
            model=str(src_take.get("model") or shot.get("model") or "seedance-2.5"),
            mode=str(shot.get("mode") or "text_to_video"),
            aspect_ratio=str(project.get("aspect_ratio") or "16:9"),
            duration=int(round(float(shot.get("duration") or 5.0))),
            resolution=target_resolution,
            draft=False,
            draft_task_id=str(draft_task_id),
        )

        prev_status = shot.get("status", "succeeded")
        shot["attempts"] = int(shot.get("attempts") or 0) + 1
        idem = make_idempotency_key(project["project_id"], shot_id, shot["attempts"], suffix=f"upgrade-{target_resolution}")
        shot["status"] = "submitting"
        shot["progress"] = 10
        shot["reserved_amount"] = est_cost
        self.save_project(project, pdir)

        try:
            submit_resp = await client.submit_video_generation(payload, idempotency_key=idem)
            new_task_id = str(submit_resp.get("id") or submit_resp.get("task_id"))
            shot["status"] = "running"
            shot["progress"] = 30
            self.save_project(project, pdir)

            final_data = await client.poll_video_generation(new_task_id, poll_interval=poll_interval)
            take_num = len(takes) + 1
            dl = await client.download_task_outputs(
                final_data,
                dest_dir=pdir / "takes",
                stem=f"{shot_id}_take{take_num}_{target_resolution}",
            )
            charged = round(float(final_data.get("charged_amount") or est_cost), 4)
            new_take = {
                "take_number": take_num,
                "task_id": new_task_id,
                "kind": "ai_video",
                "model": payload["model"],
                "resolution": final_data.get("resolution") or target_resolution,
                "is_draft": False,
                "starred": False,
                "upgraded_from_take": src_take.get("take_number"),
                "upgraded_from_task_id": draft_task_id,
                "local_video_path": dl["local_video_path"],
                "local_last_frame_path": dl["local_last_frame_path"],
                "charged_amount": charged,
                "prompt_used": payload["prompt"],
                "created_at": _utc_now_iso(),
            }
            shot["takes"].append(new_take)
            shot["active_take_index"] = len(shot["takes"]) - 1
            shot["draft"] = False
            shot["resolution"] = target_resolution
            shot["status"] = "succeeded"
            shot["progress"] = 100
            shot["reserved_amount"] = 0.0
            shot["error"] = None
            append_ledger_entry(
                project,
                operation="draft_upgrade",
                model=payload["model"],
                amount=charged,
                currency=currency,
                shot_id=shot_id,
                take_number=take_num,
                resolution=str(new_take["resolution"]),
                is_draft=False,
                simulated=False,
                task_id=new_task_id,
                note=f"Take #{src_take.get('take_number')} 480p 原种子直升 {target_resolution}",
            )
            self.save_project(project, pdir)
            return {
                "shot_id": shot_id,
                "status": "succeeded",
                "progress_pct": 100,
                "eta_sec": 0,
                "cost_estimate": charged,
                "take": new_take,
            }
        except asyncio.CancelledError:
            shot["status"] = prev_status
            shot["reserved_amount"] = 0.0
            self.save_project(project, pdir)
            raise
        except Exception as exc:
            shot["status"] = "failed"
            shot["reserved_amount"] = 0.0
            shot["error"] = str(exc)
            self.save_project(project, pdir)
            raise
