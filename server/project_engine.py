"""Elastic Project -> Chapter[] -> Shot[] production state machine with Takes history & resumable execution."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aitoken_client import (
    AiTokenClient,
    crop_image_for_aspect,
    make_idempotency_key,
    prepare_video_request_payload,
)
from budget_guard import BudgetGuardManager
from motion_renderer import render_motion_card

logger = logging.getLogger("avt.project")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", (text or "project").strip()).strip("-").lower()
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


class ProjectManager:
    """Manages AVT video projects on disk + recent project index in ${PLUGIN_DATA}."""

    def __init__(self, data_dir: Path, default_projects_root: Path | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.data_dir / "projects_index.json"
        self.default_projects_root = Path(default_projects_root) if default_projects_root else Path.cwd() / "avt-projects"
        self._lock = threading.RLock()

    def _load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_index(self, entries: list[dict[str, Any]]) -> None:
        self.index_path.write_text(json.dumps(entries[:30], indent=2, ensure_ascii=False), encoding="utf-8")

    def register_in_index(self, project: dict[str, Any], project_dir: Path) -> None:
        with self._lock:
            entries = [e for e in self._load_index() if e.get("project_id") != project["project_id"]]
            entries.insert(
                0,
                {
                    "project_id": project["project_id"],
                    "slug": project["slug"],
                    "title": project["title"],
                    "track": project.get("track", "education"),
                    "project_dir": str(project_dir.resolve()),
                    "updated_at": project.get("updated_at", _utc_now_iso()),
                },
            )
            self._save_index(entries)

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            valid = []
            for e in self._load_index():
                pdir = Path(e["project_dir"])
                if (pdir / "project.json").exists():
                    valid.append(e)
            return valid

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
        data = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
        return data, pdir

    def save_project(self, project: dict[str, Any], project_dir: Path) -> dict[str, Any]:
        pdir = Path(project_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        for sub in ("assets", "takes", "chapters", "exports"):
            (pdir / sub).mkdir(exist_ok=True)
        self._recalculate_spend(project)
        project["updated_at"] = _utc_now_iso()
        (pdir / "project.json").write_text(
            json.dumps(project, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self.register_in_index(project, pdir)
        return project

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
        root = Path(projects_root) if projects_root else self.default_projects_root
        proj_slug = slugify(slug or title)
        pid = project_id or proj_slug
        pdir = (root / proj_slug).resolve()

        existing: dict[str, Any] = {}
        if (pdir / "project.json").exists():
            try:
                existing = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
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
                norm_shots.append(normalize_shot_dict(raw_sh, chapter_id=ch_id, index=global_shot_idx))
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
        project["charged_amount"] = round(charged, 4)
        project["reserved_amount"] = round(reserved, 4)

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
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Execute a single shot (motion_card locally or ai_video via aitoken) and append a new Take."""
        takes_dir = project_dir / "takes"
        takes_dir.mkdir(parents=True, exist_ok=True)
        anchors_by_id = {a["anchor_id"]: a for a in project.get("anchors") or []}

        # Skip already-succeeded shots when resuming unless force_reroll=True
        if not force_reroll and shot.get("status") == "succeeded":
            active_idx = int(shot.get("active_take_index", -1))
            takes = shot.get("takes") or []
            if 0 <= active_idx < len(takes):
                vp = takes[active_idx].get("local_video_path")
                if vp and Path(vp).exists() and Path(vp).stat().st_size > 0:
                    return {"shot_id": shot["shot_id"], "status": "skipped_resumed", "take": takes[active_idx]}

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
            # Attach anchor image into motion card if bound and not already set
            if not payload.get("image_path") and shot.get("anchor_ids"):
                anc = anchors_by_id.get(shot["anchor_ids"][0])
                if anc and anc.get("local_path"):
                    payload["image_path"] = anc["local_path"]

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
            take = {
                "take_number": take_num,
                "task_id": None,
                "kind": "motion_card",
                "template": res["template"],
                "resolution": f"{res['width']}x{res['height']}",
                "is_draft": False,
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
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "succeeded", "take": take}

        # Path B: AI video shot via aitoken.tools
        if client is None:
            raise RuntimeError("AiTokenClient is required to execute ai_video shots.")

        eff_draft = bool(shot.get("draft")) if override_draft is None else bool(override_draft)
        est_cost = budget_guard.estimate_shot_cost(shot, currency=currency, override_draft=eff_draft)
        total_chapters = len(project.get("chapters") or [])
        total_ai_shots = sum(
            1 for ch in project.get("chapters") or [] for s in ch.get("shots") or [] if s.get("kind") == "ai_video"
        )

        allowed, block_reason = budget_guard.check_can_submit(
            available_balance=available_balance,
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
            return {"shot_id": shot["shot_id"], "status": "paused_budget", "reason": block_reason}

        # Resolve first_frame / reference inputs
        first_frame_asset_id: str | None = None
        ref_image_ids: list[str] = []
        ref_audio_id: str | None = None
        mode = str(shot.get("mode") or "text_to_video")

        # Seamless continuation from previous shot's last_frame_url (downloaded locally)
        if shot.get("chain_from_previous_last_frame") and previous_shot is not None:
            prev_takes = previous_shot.get("takes") or []
            pidx = int(previous_shot.get("active_take_index", len(prev_takes) - 1))
            if 0 <= pidx < len(prev_takes):
                lf_path = prev_takes[pidx].get("local_last_frame_path")
                if lf_path and Path(lf_path).exists():
                    cropped = crop_image_for_aspect(
                        Path(lf_path),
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
        idem_key = make_idempotency_key(project["project_id"], shot["shot_id"], shot["attempts"], suffix="draft" if eff_draft else "prod")
        shot["status"] = "submitting"
        shot["progress"] = 10
        shot["reserved_amount"] = est_cost
        self.save_project(project, project_dir)

        try:
            submit_resp = await client.submit_video_generation(payload, idempotency_key=idem_key)
            task_id = str(submit_resp.get("id") or submit_resp.get("task_id"))
            shot["status"] = "running"
            shot["progress"] = 25
            self.save_project(project, project_dir)

            def _on_prog(data: dict[str, Any]) -> None:
                if data.get("progress") is not None:
                    shot["progress"] = int(data["progress"])
                elif data.get("phase") == "submitting":
                    shot["status"] = "submitting"
                else:
                    shot["status"] = "running"

            final_data = await client.poll_video_generation(
                task_id,
                poll_interval=poll_interval,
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
            shot["reserved_amount"] = 0.0
            shot["error"] = None
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "succeeded", "take": take}
        except Exception as exc:
            shot["status"] = "failed"
            shot["reserved_amount"] = 0.0
            shot["error"] = str(exc)
            self.save_project(project, project_dir)
            return {"shot_id": shot["shot_id"], "status": "failed", "error": str(exc)}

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
        concurrency: int = 3,
        currency: str = "CNY",
        available_balance: float | None = None,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Run selected shots/chapters/project with resumability, chaining order, and concurrency control."""
        project, pdir = self.load_project(project_id_or_dir)

        targets: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        chapters = project.get("chapters") or []
        prev_shot: dict[str, Any] | None = None

        for ci, ch in enumerate(chapters):
            if pilot_only and ci > 0:
                break
            if chapter_id and ch["chapter_id"] != chapter_id:
                for s in ch.get("shots") or []:
                    prev_shot = s
                continue
            for sh in ch.get("shots") or []:
                if shot_ids and sh["shot_id"] not in shot_ids:
                    prev_shot = sh
                    continue
                targets.append((sh, prev_shot))
                prev_shot = sh

        # Partition into sequential chained shots vs independent concurrent shots
        has_chaining = any(sh.get("chain_from_previous_last_frame") for sh, _ in targets)
        results: list[dict[str, Any]] = []

        if has_chaining or concurrency <= 1:
            for sh, psh in targets:
                r = await self.execute_single_shot(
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
                    poll_interval=poll_interval,
                )
                results.append(r)
                if r.get("status") == "paused_budget":
                    break
        else:
            sem = asyncio.Semaphore(max(1, int(concurrency)))

            async def _worker(sh: dict[str, Any], psh: dict[str, Any] | None) -> dict[str, Any]:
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
                        poll_interval=poll_interval,
                    )

            results = list(await asyncio.gather(*(_worker(sh, psh) for sh, psh in targets)))

        self.save_project(project, pdir)
        return {
            "project_id": project["project_id"],
            "project_dir": str(pdir),
            "executed": len(results),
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
        """Upgrade a confirmed 480p Seedance draft take to 1080p using its draft_task_id."""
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
            return {"shot_id": shot_id, "status": "paused_budget", "reason": reason}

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

        shot["attempts"] = int(shot.get("attempts") or 0) + 1
        idem = make_idempotency_key(project["project_id"], shot_id, shot["attempts"], suffix=f"upgrade-{target_resolution}")
        shot["status"] = "submitting"
        self.save_project(project, pdir)

        submit_resp = await client.submit_video_generation(payload, idempotency_key=idem)
        new_task_id = str(submit_resp.get("id") or submit_resp.get("task_id"))
        final_data = await client.poll_video_generation(new_task_id, poll_interval=poll_interval)

        take_num = len(takes) + 1
        dl = await client.download_task_outputs(
            final_data,
            dest_dir=pdir / "takes",
            stem=f"{shot_id}_take{take_num}_{target_resolution}",
        )
        new_take = {
            "take_number": take_num,
            "task_id": new_task_id,
            "kind": "ai_video",
            "model": payload["model"],
            "resolution": final_data.get("resolution") or target_resolution,
            "is_draft": False,
            "upgraded_from_take": src_take.get("take_number"),
            "upgraded_from_task_id": draft_task_id,
            "local_video_path": dl["local_video_path"],
            "local_last_frame_path": dl["local_last_frame_path"],
            "charged_amount": round(float(final_data.get("charged_amount") or est_cost), 4),
            "prompt_used": payload["prompt"],
            "created_at": _utc_now_iso(),
        }
        shot["takes"].append(new_take)
        shot["active_take_index"] = len(shot["takes"]) - 1
        shot["draft"] = False
        shot["resolution"] = target_resolution
        shot["status"] = "succeeded"
        shot["progress"] = 100
        self.save_project(project, pdir)
        return {"shot_id": shot_id, "status": "succeeded", "take": new_take}
