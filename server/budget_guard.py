"""Budget guardrails, accurate cost estimation, cost ledger summarization, and pilot-chapter safety gates."""

from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from errors import atomic_write_json

logger = logging.getLogger("avt.budget")

_MODEL_RATES_CNY: dict[str, tuple[float, float, float]] = {
    "seedance-2.5": (0.025, 0.072, 0.105),
    "seedance-2.0": (0.020, 0.058, 0.085),
    "seedance-flash": (0.015, 0.036, 0.055),
    "wan-3.0": (0.022, 0.060, 0.095),
}
DEFAULT_PER_SECOND_CNY: dict[tuple[str, str], float] = {
    (m, res): rate for m, rates in _MODEL_RATES_CNY.items() for res, rate in zip(("480p", "720p", "1080p"), rates)
}


def _opt_floor(val: Any) -> float | None:
    if val is None:
        return None
    f = float(val)
    if not math.isfinite(f):
        raise ValueError("min_balance_floor must be a finite number.")
    return round(f, 2) if f > 0 else None


def _finite_float(val: Any, name: str) -> float:
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be a finite number.")
    return f


@dataclass
class BudgetGuardConfig:
    """User-configurable financial safety guardrails."""

    min_balance_floor_cny: float | None = 20.0
    min_balance_floor_usd: float | None = 5.0
    default_project_budget_cny: float = 50.0
    default_project_budget_usd: float = 10.0
    require_pilot_for_long_projects: bool = True
    pilot_shot_threshold: int = 8

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def floor_for_currency(self, currency: str) -> float | None:
        return self.min_balance_floor_usd if currency.upper() == "USD" else self.min_balance_floor_cny

    def default_budget_for_currency(self, currency: str) -> float:
        return self.default_project_budget_usd if currency.upper() == "USD" else self.default_project_budget_cny

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BudgetGuardConfig":
        return cls(
            min_balance_floor_cny=_opt_floor(data.get("min_balance_floor_cny", 20.0)),
            min_balance_floor_usd=_opt_floor(data.get("min_balance_floor_usd", 5.0)),
            default_project_budget_cny=max(1.0, round(float(data.get("default_project_budget_cny", 50.0)), 2)),
            default_project_budget_usd=max(0.5, round(float(data.get("default_project_budget_usd", 10.0)), 2)),
            require_pilot_for_long_projects=bool(data.get("require_pilot_for_long_projects", True)),
            pilot_shot_threshold=max(2, int(data.get("pilot_shot_threshold", 8))),
        )


def _index_models_catalog(models_catalog: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]] | None:
    if not models_catalog:
        return None
    index: dict[str, dict[str, Any]] = {}
    for item in models_catalog:
        mid, pricing = str(item.get("id", "")).lower(), item.get("pricing")
        if mid and mid not in index and isinstance(pricing, dict):
            index[mid] = pricing
    return index


def _lookup_rate_per_second(
    model: str, resolution: str, *, draft: bool = False, currency: str = "CNY",
    models_catalog: list[dict[str, Any]] | None = None, catalog_index: dict[str, dict[str, Any]] | None = None,
) -> float:
    eff_res = "480p" if draft else (resolution or "720p").lower()
    m_low = (model or "seedance-2.5").lower()
    pricing = catalog_index.get(m_low) if catalog_index is not None else None
    if pricing is None and catalog_index is None and models_catalog:
        pricing = next((it["pricing"] for it in models_catalog if str(it.get("id", "")).lower() == m_low and isinstance(it.get("pricing"), dict)), None)
    if pricing:
        if pricing.get(f"{eff_res}_per_second") is not None:
            return float(pricing[f"{eff_res}_per_second"])
        per_res = pricing.get("per_second_by_resolution") or pricing.get("resolutions") or {}
        if isinstance(per_res, dict) and eff_res in per_res:
            return float(per_res[eff_res])
        if pricing.get("per_second") is not None:
            return float(pricing["per_second"]) * {"480p": 0.35, "1080p": 1.45}.get(eff_res, 1.0)
    rate_cny = DEFAULT_PER_SECOND_CNY.get((m_low, eff_res))
    if rate_cny is None:
        fb = _MODEL_RATES_CNY["seedance-flash" if ("flash" in m_low or "mini" in m_low) else "seedance-2.5"]
        rate_cny = {"480p": fb[0], "720p": fb[1], "1080p": fb[2]}.get(eff_res, fb[1])
    return round(rate_cny / 7.0, 5) if currency.upper() == "USD" else rate_cny


def summarize_cost_ledger(project: dict[str, Any], *, currency: str = "CNY") -> dict[str, Any]:
    """Summarize the project's full itemized Cost Ledger (real vs draft vs free/simulated)."""
    entries = list(project.get("cost_ledger") or [])
    cur = currency.upper()
    total_real = total_draft = total_final = total_image = 0.0
    simulated_count = free_motion_count = 0
    by_model: dict[str, float] = {}
    by_shot: dict[str, float] = {}

    for e in entries:
        amt = float(e.get("amount") or 0.0)
        if e.get("simulated", False):
            simulated_count += 1
            continue
        op = str(e.get("operation") or "ai_video")
        if op == "motion_card":
            free_motion_count += 1
        total_real += amt
        if op == "image_anchor":
            total_image += amt
        elif e.get("is_draft"):
            total_draft += amt
        else:
            total_final += amt
        m = str(e.get("model") or op)
        by_model[m] = round(by_model.get(m, 0.0) + amt, 4)
        if sid := str(e.get("shot_id") or ""):
            by_shot[sid] = round(by_shot.get(sid, 0.0) + amt, 4)

    return {
        "currency": cur, "currency_symbol": "$" if cur == "USD" else "¥", "entry_count": len(entries),
        "total_charged": round(total_real, 4), "draft_charged": round(total_draft, 4),
        "final_hd_charged": round(total_final, 4), "image_anchor_charged": round(total_image, 4),
        "free_motion_renders": free_motion_count, "simulated_dry_runs": simulated_count,
        "by_model": by_model, "by_shot": by_shot, "budget_limit": project.get("budget_limit"), "entries": entries,
    }


class BudgetGuardManager:
    """Manages persistent atomic budget guardrails, project cost forecasts, and pre-flight checks."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "budget_guardrails.json"
        self._lock = threading.RLock()
        self._config = self._load()

    def _load(self) -> BudgetGuardConfig:
        if self.config_path.exists():
            try:
                return BudgetGuardConfig.from_dict(json.loads(self.config_path.read_text(encoding="utf-8")))
            except Exception as exc:
                logger.warning("Failed to parse budget_guardrails.json: %s", exc)
        return BudgetGuardConfig()

    def _save(self) -> None:
        atomic_write_json(self.config_path, self._config.to_dict(), private=True)

    def get_config(self) -> BudgetGuardConfig:
        with self._lock:
            return replace(self._config)

    def update_config(
        self, *, min_balance_floor: Any = ..., currency: str = "CNY",
        min_balance_floor_cny: Any = ..., min_balance_floor_usd: Any = ...,
        default_project_budget: Any = ..., default_project_budget_cny: Any = ...,
        default_project_budget_usd: Any = ..., require_pilot_for_long_projects: Any = ...,
        pilot_shot_threshold: Any = ...,
    ) -> BudgetGuardConfig:
        with self._lock:
            is_usd, c = currency.upper() == "USD", self._config
            if min_balance_floor is not ...:
                setattr(c, "min_balance_floor_usd" if is_usd else "min_balance_floor_cny", _opt_floor(min_balance_floor))
            if min_balance_floor_cny is not ...:
                c.min_balance_floor_cny = _opt_floor(min_balance_floor_cny)
            if min_balance_floor_usd is not ...:
                c.min_balance_floor_usd = _opt_floor(min_balance_floor_usd)
            if default_project_budget not in (..., None):
                setattr(c, "default_project_budget_usd" if is_usd else "default_project_budget_cny", max(0.5, round(_finite_float(default_project_budget, "default_project_budget"), 2)))
            if default_project_budget_cny not in (..., None):
                c.default_project_budget_cny = max(1.0, round(_finite_float(default_project_budget_cny, "default_project_budget_cny"), 2))
            if default_project_budget_usd not in (..., None):
                c.default_project_budget_usd = max(0.5, round(_finite_float(default_project_budget_usd, "default_project_budget_usd"), 2))
            if require_pilot_for_long_projects not in (..., None):
                c.require_pilot_for_long_projects = bool(require_pilot_for_long_projects)
            if pilot_shot_threshold not in (..., None):
                c.pilot_shot_threshold = max(2, int(pilot_shot_threshold))
            self._save()
            return replace(c)

    def estimate_shot_cost(
        self, shot: dict[str, Any], *, currency: str = "CNY",
        models_catalog: list[dict[str, Any]] | None = None, catalog_index: dict[str, dict[str, Any]] | None = None,
        override_draft: bool | None = None, override_resolution: str | None = None,
    ) -> float:
        if shot.get("kind") == "motion_card":
            return 0.0
        dur = max(1.0, float(shot.get("duration") or 5.0))
        draft = bool(shot.get("draft")) if override_draft is None else bool(override_draft)
        rate = _lookup_rate_per_second(
            str(shot.get("model") or "seedance-2.5"), override_resolution or str(shot.get("resolution") or "720p"),
            draft=draft, currency=currency, models_catalog=models_catalog, catalog_index=catalog_index,
        )
        return round(rate * dur, 2)

    def estimate_project_cost(
        self, project: dict[str, Any], *, currency: str = "CNY", models_catalog: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build a transparent cost breakdown (by chapter & shot, draft vs 1080p) in O(M + S)."""
        cur_upper = currency.upper()
        cat_index = _index_models_catalog(models_catalog)
        rate_cache: dict[tuple[str, str, bool], float] = {}

        def _rate(model: str, res: str, draft: bool) -> float:
            key = (model, res, draft)
            if (val := rate_cache.get(key)) is None:
                val = rate_cache[key] = _lookup_rate_per_second(model, res, draft=draft, currency=cur_upper, catalog_index=cat_index)
            return val

        chapters_out: list[dict[str, Any]] = []
        tot_cfg = tot_draft = tot_hd = tot_dur = 0.0
        ai_cnt = motion_cnt = 0

        for ch in project.get("chapters") or []:
            ch_cfg = ch_draft = ch_hd = 0.0
            shots_out: list[dict[str, Any]] = []
            for sh in ch.get("shots") or []:
                dur = float(sh.get("duration") or 5.0)
                tot_dur += dur
                if sh.get("kind") == "motion_card":
                    motion_cnt += 1
                    est = est_d = est_h = 0.0
                else:
                    ai_cnt += 1
                    ed, ms, rs, df = max(1.0, dur), str(sh.get("model") or "seedance-2.5"), str(sh.get("resolution") or "720p"), bool(sh.get("draft"))
                    est, est_d, est_h = round(_rate(ms, rs, df) * ed, 2), round(_rate(ms, rs, True) * ed, 2), round(_rate(ms, "1080p", False) * ed, 2)
                ch_cfg, ch_draft, ch_hd = ch_cfg + est, ch_draft + est_d, ch_hd + est_h
                shots_out.append({
                    "shot_id": sh.get("shot_id"), "title": sh.get("title"), "kind": sh.get("kind"), "duration": dur,
                    "estimated_cost": round(est, 2), "draft_480p_cost": round(est_d, 2), "hd_1080p_cost": round(est_h, 2),
                })
            tot_cfg, tot_draft, tot_hd = tot_cfg + ch_cfg, tot_draft + ch_draft, tot_hd + ch_hd
            chapters_out.append({
                "chapter_id": ch.get("chapter_id"), "title": ch.get("title"),
                "estimated_cost": round(ch_cfg, 2), "draft_480p_cost": round(ch_draft, 2), "hd_1080p_cost": round(ch_hd, 2), "shots": shots_out,
            })

        cfg = self.get_config()
        proj_budget = float(project.get("budget_limit") or cfg.default_budget_for_currency(cur_upper))
        needs_pilot = cfg.require_pilot_for_long_projects and (len(chapters_out) > 1 or ai_cnt >= cfg.pilot_shot_threshold)
        return {
            "currency": cur_upper, "currency_symbol": "$" if cur_upper == "USD" else "¥",
            "ai_shots_count": ai_cnt, "motion_card_shots_count": motion_cnt, "total_duration_seconds": round(tot_dur, 1),
            "estimated_total_configured": round(tot_cfg, 2), "estimated_all_draft_480p": round(tot_draft, 2),
            "estimated_all_1080p": round(tot_hd, 2),
            "estimated_range": {"low": round(tot_draft, 2), "configured": round(tot_cfg, 2), "high": round(tot_hd, 2)},
            "project_budget_limit": round(proj_budget, 2), "min_balance_floor": cfg.floor_for_currency(cur_upper),
            "exceeds_project_budget": tot_cfg > proj_budget, "recommend_pilot_first": needs_pilot,
            "first_chapter_estimate": chapters_out[0]["estimated_cost"] if chapters_out else 0.0, "chapters": chapters_out,
        }

    def check_can_submit(
        self, *, available_balance: float | None, project_spent: float, project_reserved: float,
        project_budget: float | None, estimated_next_cost: float, currency: str = "CNY",
        is_pilot: bool = False, pilot_approved: bool = False, total_chapters: int = 1, total_ai_shots: int = 1,
    ) -> tuple[bool, str | None]:
        """Pre-flight safety check executed before submitting any paid AI video job."""
        for fname, fval in (("estimated_next_cost", estimated_next_cost), ("project_spent", project_spent), ("project_reserved", project_reserved), ("available_balance", available_balance), ("project_budget", project_budget)):
            if fval is not None and not math.isfinite(float(fval)):
                return False, f"invalid_numeric_budget_parameter: {fname} 必须为有限数值，已拒绝提交以防绕过预算护栏。"
        if estimated_next_cost <= 0:
            return True, None
        cfg, sym = self.get_config(), "$" if currency.upper() == "USD" else "¥"
        if cfg.require_pilot_for_long_projects and (total_chapters > 1 or total_ai_shots >= cfg.pilot_shot_threshold) and not is_pilot and not pilot_approved:
            return False, "pilot_gate_required: 检测到多章节/长视频工程，费用护栏要求先执行首章试拍（pilot_only=True），待用户确认风格与效果后再放行后续章节批量生成。"
        floor = cfg.floor_for_currency(currency)
        if floor is not None and available_balance is not None and (available_balance <= floor or (available_balance - estimated_next_cost) < floor):
            return False, f"min_balance_floor_reached: 当前可用余额 {sym}{available_balance:.2f}，扣除预估 {sym}{estimated_next_cost:.2f} 后将低于账户保底水位 {sym}{floor:.2f}，已自动暂停队列。"
        eff_budget = float(project_budget) if project_budget is not None else cfg.default_budget_for_currency(currency)
        projected = project_spent + project_reserved + estimated_next_cost
        if projected > eff_budget + 1e-6:
            return False, f"project_budget_exceeded: 本工程累计已结算 {sym}{project_spent:.2f} + 在途冻结 {sym}{project_reserved:.2f} + 本镜预估 {sym}{estimated_next_cost:.2f} = {sym}{projected:.2f}，超出工程预算上限 {sym}{eff_budget:.2f}。"
        return True, None
