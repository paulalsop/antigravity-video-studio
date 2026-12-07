"""Budget guardrails, accurate cost estimation, cost ledger summarization, and pilot-chapter safety gates."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from errors import atomic_write_json

logger = logging.getLogger("avt.budget")

# Fallback per-second reference prices (CNY) when /v1/models catalog has not yet been fetched.
# USD prices are approximated at 1/7.0 when dynamic model pricing is absent.
DEFAULT_PER_SECOND_CNY: dict[tuple[str, str], float] = {
    ("seedance-2.5", "480p"): 0.025,
    ("seedance-2.5", "720p"): 0.072,
    ("seedance-2.5", "1080p"): 0.105,
    ("seedance-2.0", "480p"): 0.020,
    ("seedance-2.0", "720p"): 0.058,
    ("seedance-2.0", "1080p"): 0.085,
    ("seedance-flash", "480p"): 0.015,
    ("seedance-flash", "720p"): 0.036,
    ("seedance-flash", "1080p"): 0.055,
    ("wan-3.0", "480p"): 0.022,
    ("wan-3.0", "720p"): 0.060,
    ("wan-3.0", "1080p"): 0.095,
}


@dataclass
class BudgetGuardConfig:
    """User-configurable financial safety guardrails."""

    # Pause batch jobs if available account balance would fall to or below this floor.
    min_balance_floor_cny: float | None = 20.0
    min_balance_floor_usd: float | None = 5.0

    # Default hard spend cap per project (charged + reserved).
    default_project_budget_cny: float = 50.0
    default_project_budget_usd: float = 10.0

    # Require pilot/Chapter-1 confirmation before batching multi-chapter / long projects.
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
        def _opt_float(val: Any, default: float | None) -> float | None:
            if val is None:
                return None
            f = float(val)
            return round(f, 2) if f > 0 else None

        return cls(
            min_balance_floor_cny=_opt_float(data.get("min_balance_floor_cny", 20.0), 20.0),
            min_balance_floor_usd=_opt_float(data.get("min_balance_floor_usd", 5.0), 5.0),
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
        mid = str(item.get("id", "")).lower()
        if mid and mid not in index:
            pricing = item.get("pricing")
            if isinstance(pricing, dict):
                index[mid] = pricing
    return index


def _lookup_rate_per_second(
    model: str,
    resolution: str,
    *,
    draft: bool = False,
    currency: str = "CNY",
    models_catalog: list[dict[str, Any]] | None = None,
    catalog_index: dict[str, dict[str, Any]] | None = None,
) -> float:
    eff_res = "480p" if draft else (resolution or "720p").lower()
    m_low = (model or "seedance-2.5").lower()

    pricing = None
    if catalog_index is not None:
        pricing = catalog_index.get(m_low)
    elif models_catalog:
        for item in models_catalog:
            if str(item.get("id", "")).lower() == m_low:
                p = item.get("pricing")
                if isinstance(p, dict):
                    pricing = p
                break

    if pricing:
        res_key = f"{eff_res}_per_second"
        if res_key in pricing and pricing[res_key] is not None:
            return float(pricing[res_key])
        per_res = pricing.get("per_second_by_resolution") or pricing.get("resolutions") or {}
        if isinstance(per_res, dict) and eff_res in per_res:
            return float(per_res[eff_res])
        if "per_second" in pricing and pricing["per_second"] is not None:
            base = float(pricing["per_second"])
            if eff_res == "480p":
                return base * 0.35
            if eff_res == "1080p":
                return base * 1.45
            return base

    rate_cny = DEFAULT_PER_SECOND_CNY.get((m_low, eff_res))
    if rate_cny is None:
        if "flash" in m_low or "mini" in m_low:
            rate_cny = {"480p": 0.015, "720p": 0.036, "1080p": 0.055}.get(eff_res, 0.036)
        else:
            rate_cny = {"480p": 0.025, "720p": 0.072, "1080p": 0.105}.get(eff_res, 0.072)

    if currency.upper() == "USD":
        return round(rate_cny / 7.0, 5)
    return rate_cny


def summarize_cost_ledger(project: dict[str, Any], *, currency: str = "CNY") -> dict[str, Any]:
    """Summarize the project's full itemized Cost Ledger (real vs draft vs free/simulated)."""
    entries = list(project.get("cost_ledger") or [])
    symbol = "$" if currency.upper() == "USD" else "¥"
    total_real = 0.0
    total_draft = 0.0
    total_final = 0.0
    total_image = 0.0
    simulated_count = 0
    free_motion_count = 0
    by_model: dict[str, float] = {}
    by_shot: dict[str, float] = {}

    for e in entries:
        amt = float(e.get("amount") or 0.0)
        is_sim = bool(e.get("simulated", False))
        op = str(e.get("operation") or "ai_video")
        if is_sim:
            simulated_count += 1
            continue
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
        sid = str(e.get("shot_id") or "")
        if sid:
            by_shot[sid] = round(by_shot.get(sid, 0.0) + amt, 4)

    return {
        "currency": currency.upper(),
        "currency_symbol": symbol,
        "entry_count": len(entries),
        "total_charged": round(total_real, 4),
        "draft_charged": round(total_draft, 4),
        "final_hd_charged": round(total_final, 4),
        "image_anchor_charged": round(total_image, 4),
        "free_motion_renders": free_motion_count,
        "simulated_dry_runs": simulated_count,
        "by_model": by_model,
        "by_shot": by_shot,
        "budget_limit": project.get("budget_limit"),
        "entries": entries,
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
        self,
        *,
        min_balance_floor: Any = ...,
        currency: str = "CNY",
        min_balance_floor_cny: Any = ...,
        min_balance_floor_usd: Any = ...,
        default_project_budget: Any = ...,
        default_project_budget_cny: Any = ...,
        default_project_budget_usd: Any = ...,
        require_pilot_for_long_projects: Any = ...,
        pilot_shot_threshold: Any = ...,
    ) -> BudgetGuardConfig:
        with self._lock:
            cur = currency.upper()
            if min_balance_floor is not ...:
                val = None if (min_balance_floor is None or float(min_balance_floor) <= 0) else round(float(min_balance_floor), 2)
                if cur == "USD":
                    self._config.min_balance_floor_usd = val
                else:
                    self._config.min_balance_floor_cny = val
            if min_balance_floor_cny is not ...:
                self._config.min_balance_floor_cny = (
                    None if (min_balance_floor_cny is None or float(min_balance_floor_cny) <= 0) else round(float(min_balance_floor_cny), 2)
                )
            if min_balance_floor_usd is not ...:
                self._config.min_balance_floor_usd = (
                    None if (min_balance_floor_usd is None or float(min_balance_floor_usd) <= 0) else round(float(min_balance_floor_usd), 2)
                )
            if default_project_budget is not ... and default_project_budget is not None:
                bval = max(0.5, round(float(default_project_budget), 2))
                if cur == "USD":
                    self._config.default_project_budget_usd = bval
                else:
                    self._config.default_project_budget_cny = bval
            if default_project_budget_cny is not ... and default_project_budget_cny is not None:
                self._config.default_project_budget_cny = max(1.0, round(float(default_project_budget_cny), 2))
            if default_project_budget_usd is not ... and default_project_budget_usd is not None:
                self._config.default_project_budget_usd = max(0.5, round(float(default_project_budget_usd), 2))
            if require_pilot_for_long_projects is not ... and require_pilot_for_long_projects is not None:
                self._config.require_pilot_for_long_projects = bool(require_pilot_for_long_projects)
            if pilot_shot_threshold is not ... and pilot_shot_threshold is not None:
                self._config.pilot_shot_threshold = max(2, int(pilot_shot_threshold))
            self._save()
            return self.get_config()

    def estimate_shot_cost(
        self,
        shot: dict[str, Any],
        *,
        currency: str = "CNY",
        models_catalog: list[dict[str, Any]] | None = None,
        catalog_index: dict[str, dict[str, Any]] | None = None,
        override_draft: bool | None = None,
        override_resolution: str | None = None,
    ) -> float:
        if shot.get("kind") == "motion_card":
            return 0.0
        duration = max(1.0, float(shot.get("duration") or 5.0))
        model = str(shot.get("model") or "seedance-2.5")
        draft = bool(shot.get("draft")) if override_draft is None else bool(override_draft)
        res = override_resolution or str(shot.get("resolution") or "720p")
        rate = _lookup_rate_per_second(
            model,
            res,
            draft=draft,
            currency=currency,
            models_catalog=models_catalog,
            catalog_index=catalog_index,
        )
        return round(rate * duration, 2)

    def estimate_project_cost(
        self,
        project: dict[str, Any],
        *,
        currency: str = "CNY",
        models_catalog: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build a transparent cost breakdown (by chapter & shot, draft vs 1080p comparison) in O(M + S)."""
        cur_upper = currency.upper()
        symbol = "$" if cur_upper == "USD" else "¥"
        cat_index = _index_models_catalog(models_catalog)
        rate_cache: dict[tuple[str, str, bool], float] = {}

        def _rate(model: str, res: str, draft: bool) -> float:
            key = (model, res, draft)
            val = rate_cache.get(key)
            if val is None:
                val = _lookup_rate_per_second(model, res, draft=draft, currency=cur_upper, catalog_index=cat_index)
                rate_cache[key] = val
            return val

        chapters_out: list[dict[str, Any]] = []
        total_configured = 0.0
        total_draft = 0.0
        total_hd = 0.0
        ai_shots_count = 0
        motion_shots_count = 0
        total_duration = 0.0

        for ch in project.get("chapters") or []:
            ch_cost = 0.0
            ch_draft = 0.0
            ch_hd = 0.0
            shots_out: list[dict[str, Any]] = []
            for sh in ch.get("shots") or []:
                dur = float(sh.get("duration") or 5.0)
                total_duration += dur
                if sh.get("kind") == "motion_card":
                    motion_shots_count += 1
                    est = est_draft = est_hd = 0.0
                else:
                    ai_shots_count += 1
                    eff_dur = max(1.0, dur)
                    m_str = str(sh.get("model") or "seedance-2.5")
                    r_str = str(sh.get("resolution") or "720p")
                    is_draft = bool(sh.get("draft"))
                    est = round(_rate(m_str, r_str, is_draft) * eff_dur, 2)
                    est_draft = round(_rate(m_str, r_str, True) * eff_dur, 2)
                    est_hd = round(_rate(m_str, "1080p", False) * eff_dur, 2)
                ch_cost += est
                ch_draft += est_draft
                ch_hd += est_hd
                shots_out.append(
                    {
                        "shot_id": sh.get("shot_id"),
                        "title": sh.get("title"),
                        "kind": sh.get("kind"),
                        "duration": dur,
                        "estimated_cost": round(est, 2),
                        "draft_480p_cost": round(est_draft, 2),
                        "hd_1080p_cost": round(est_hd, 2),
                    }
                )
            total_configured += ch_cost
            total_draft += ch_draft
            total_hd += ch_hd
            chapters_out.append(
                {
                    "chapter_id": ch.get("chapter_id"),
                    "title": ch.get("title"),
                    "estimated_cost": round(ch_cost, 2),
                    "draft_480p_cost": round(ch_draft, 2),
                    "hd_1080p_cost": round(ch_hd, 2),
                    "shots": shots_out,
                }
            )

        cfg = self.get_config()
        project_budget = project.get("budget_limit") or cfg.default_budget_for_currency(currency)
        needs_pilot = cfg.require_pilot_for_long_projects and (
            len(chapters_out) > 1 or ai_shots_count >= cfg.pilot_shot_threshold
        )

        return {
            "currency": currency.upper(),
            "currency_symbol": symbol,
            "ai_shots_count": ai_shots_count,
            "motion_card_shots_count": motion_shots_count,
            "total_duration_seconds": round(total_duration, 1),
            "estimated_total_configured": round(total_configured, 2),
            "estimated_all_draft_480p": round(total_draft, 2),
            "estimated_all_1080p": round(total_hd, 2),
            "estimated_range": {
                "low": round(total_draft, 2),
                "configured": round(total_configured, 2),
                "high": round(total_hd, 2),
            },
            "project_budget_limit": round(float(project_budget), 2),
            "min_balance_floor": cfg.floor_for_currency(currency),
            "exceeds_project_budget": total_configured > float(project_budget),
            "recommend_pilot_first": needs_pilot,
            "first_chapter_estimate": chapters_out[0]["estimated_cost"] if chapters_out else 0.0,
            "chapters": chapters_out,
        }

    def check_can_submit(
        self,
        *,
        available_balance: float | None,
        project_spent: float,
        project_reserved: float,
        project_budget: float | None,
        estimated_next_cost: float,
        currency: str = "CNY",
        is_pilot: bool = False,
        pilot_approved: bool = False,
        total_chapters: int = 1,
        total_ai_shots: int = 1,
    ) -> tuple[bool, str | None]:
        """Pre-flight safety check executed before submitting any paid AI video job."""
        if estimated_next_cost <= 0:
            return True, None

        cfg = self.get_config()
        sym = "$" if currency.upper() == "USD" else "¥"

        # 1. Pilot / Chapter-1 gate for multi-chapter or long courses.
        if (
            cfg.require_pilot_for_long_projects
            and (total_chapters > 1 or total_ai_shots >= cfg.pilot_shot_threshold)
            and not is_pilot
            and not pilot_approved
        ):
            return (
                False,
                "pilot_gate_required: 检测到多章节/长视频工程，费用护栏要求先执行首章试拍（pilot_only=True），"
                "待用户确认风格与效果后再放行后续章节批量生成。",
            )

        # 2. Account minimum balance floor check.
        floor = cfg.floor_for_currency(currency)
        if floor is not None and available_balance is not None:
            if available_balance <= floor or (available_balance - estimated_next_cost) < floor:
                return (
                    False,
                    f"min_balance_floor_reached: 当前可用余额 {sym}{available_balance:.2f}，"
                    f"扣除预估 {sym}{estimated_next_cost:.2f} 后将低于账户保底水位 {sym}{floor:.2f}，已自动暂停队列。",
                )

        # 3. Single-project budget cap check (charged + reserved + next).
        eff_budget = float(project_budget) if project_budget is not None else cfg.default_budget_for_currency(currency)
        projected = project_spent + project_reserved + estimated_next_cost
        if projected > eff_budget + 1e-6:
            return (
                False,
                f"project_budget_exceeded: 本工程累计已结算 {sym}{project_spent:.2f} + 在途冻结 {sym}{project_reserved:.2f} "
                f"+ 本镜预估 {sym}{estimated_next_cost:.2f} = {sym}{projected:.2f}，超出工程预算上限 {sym}{eff_budget:.2f}。",
            )

        return True, None
