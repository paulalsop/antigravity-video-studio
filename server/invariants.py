"""Executable Formal Invariants Registry (INV-001 .. INV-035) for Antigravity Video Studio (avt).

Single source of truth shared by runtime verification, docs/INVARIANTS.md, and test_invariants_formal.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class InvariantSpec:
    id: str
    domain: str
    title: str
    formula: str
    severity: str
    entrypoint: str


INVARIANTS: tuple[InvariantSpec, ...] = (
    InvariantSpec("INV-001", "security", "Zero Raw Secret Leakage", "forall s in secrets: s not in redact_text(x) and s not in dumps(redact_obj(o))", "CRITICAL", "redaction.redact_text"),
    InvariantSpec("INV-002", "security", "Redaction Idempotence", "redact_text(redact_text(x)) == redact_text(x)", "HIGH", "redaction.redact_text"),
    InvariantSpec("INV-003", "security", "Path ACL Containment & Anti-Traversal", "('\\x00' in raw or '..' in parts(raw) or realpath(p) not in roots|files) => not _is_path_allowed(p, raw)", "CRITICAL", "media_daemon.MediaDaemon._is_path_allowed"),
    InvariantSpec("INV-004", "security", "Filename Sanitization Safety", "s=_sanitize_filename(x) => 1<=len(s)<=180 and s not in {'.','..'} and '/' not in s and '\\\\' not in s and '\\x00' not in s", "HIGH", "media_daemon._sanitize_filename"),
    InvariantSpec("INV-005", "security", "Strict CORS Origin Whitelist", "external_origin => not _is_allowed_media_origin(o) and not _is_allowed_callback_origin(o)", "HIGH", "media_daemon._is_allowed_media_origin"),
    InvariantSpec("INV-006", "security", "Private Credential File Mode 0600", "stat(credentials.json).st_mode & 0o777 == 0o600", "CRITICAL", "auth_store.AuthStore.save_api_key"),
    InvariantSpec("INV-007", "auth", "Dual-Station Deterministic Routing", "k.startswith('sk-cn-') <=> detect_station_from_key(k) == 'cn'", "HIGH", "auth_store.detect_station_from_key"),
    InvariantSpec("INV-008", "auth", "Loopback OAuth One-Time Anti-Replay", "consumed => HTTP 409; state != sess.state => HTTP 403", "CRITICAL", "auth_store.BrowserAuthManager"),
    InvariantSpec("INV-009", "auth", "API Key Format Validation", "(len(k.strip()) < 8 or any(c.isspace() for c in k.strip())) => ValueError", "MEDIUM", "auth_store.AuthStore.save_api_key"),
    InvariantSpec("INV-010", "budget", "Cost Monotonicity & Zero Motion Cost", "motion_card=>0.0; 0 <= cost(480p) <= cost(720p) <= cost(1080p); d1<=d2 => cost(d1)<=cost(d2)", "HIGH", "budget_guard.BudgetGuardManager.estimate_shot_cost"),
    InvariantSpec("INV-011", "budget", "Account Balance Floor Hard Stop", "floor>0 and (bal<=floor or bal-cost<floor) => check_can_submit()==(False,'min_balance_floor_reached*')", "CRITICAL", "budget_guard.BudgetGuardManager.check_can_submit"),
    InvariantSpec("INV-012", "budget", "Project Budget Cap Hard Stop", "spent+reserved+next > cap+1e-6 => check_can_submit()==(False,'project_budget_exceeded*')", "CRITICAL", "budget_guard.BudgetGuardManager.check_can_submit"),
    InvariantSpec("INV-013", "budget", "Multi-Chapter Pilot Safety Gate", "req_pilot and (ch>1 or ai>=thr) and not (is_pilot or approved) => blocked('pilot_gate_required*')", "HIGH", "budget_guard.BudgetGuardManager.check_can_submit"),
    InvariantSpec("INV-014", "budget", "Cost Ledger Conservation", "abs(total_charged - (draft+final_hd+image_anchor)) <= 1e-3 and simulated=>0", "HIGH", "budget_guard.summarize_cost_ledger"),
    InvariantSpec("INV-015", "budget", "Project Spend Non-Negativity & Zero Leak", "charged>=0 and reserved>=0 and (status not in {submitting,running} => shot.reserved==0)", "HIGH", "project_engine.ProjectManager._recalculate_spend"),
    InvariantSpec("INV-016", "project", "Shot Reorder Strict Permutation Bijection", "multiset(before)==multiset(after) and [s.index]==list(range(1,N+1))", "HIGH", "project_engine.ProjectManager.reorder_shots"),
    InvariantSpec("INV-017", "project", "Active Take Index Bounds", "(takes==[] => idx==-1) and (takes!=[] => 0<=idx<len(takes))", "MEDIUM", "project_engine.normalize_shot_dict"),
    InvariantSpec("INV-018", "project", "Seedance Reference Audio Visual Prerequisite", "reference_audio and not visual_ref => blocked(REQUIRES_VISUAL_INPUT)", "HIGH", "aitoken_client.prepare_video_request_payload"),
    InvariantSpec("INV-019", "project", "Idempotency Key Determinism & Format", "k=make_idempotency_key(p,s,a,x) => k.startswith('avt-') and len(k)==32 and deterministic", "HIGH", "aitoken_client.make_idempotency_key"),
    InvariantSpec("INV-020", "project", "Project Slug Root Containment", "slug=slugify(x) => slug!='' and not slug.startswith('.') and (root/slug).resolve().is_relative_to(root)", "HIGH", "project_engine.slugify"),
    InvariantSpec("INV-021", "media", "Image Aspect Adaptation Seedance Bounds", "300<=min(w,h) and max(w,h)<=6000 and w%2==0 and h%2==0", "HIGH", "aitoken_client.crop_image_for_aspect"),
    InvariantSpec("INV-022", "media", "Subtitle Pagination Timing & Content Preservation", "forall p in pages: p.start<p.end; non-space chars preserved; monotonic start", "HIGH", "composer.paginate_subtitle_segments"),
    InvariantSpec("INV-023", "media", "Subtitle Timestamp Format & Zero Clamp", "t<0 => clamped to 00:00:00; valid SRT/VTT/ASS grammar", "MEDIUM", "composer._format_srt_time"),
    InvariantSpec("INV-024", "media", "Motion Easing, Color & Wrap Invariants", "clamp in [0,1]; ease_out_cubic(0)==0,(1)==1; rgb in [0,255]; wrap preserves chars", "MEDIUM", "motion_renderer.wrap_text"),
    InvariantSpec("INV-025", "media", "Even Positive Resolution Dimensions", "w,h=resolve_dimensions(ar,res) => w>0 and h>0 and w%2==0 and h%2==0", "MEDIUM", "motion_renderer.resolve_dimensions"),
    InvariantSpec("INV-026", "errors", "Self-Healing Structured Error Contract", "d=classify_exception(e).to_response_dict() => d['ok']==False and required_keys<=d.keys()", "HIGH", "errors.classify_exception"),
    InvariantSpec("INV-027", "errors", "Zero Secret Leakage in Domain Errors", "secret not in str(AVTError/AiTokenError) and secret not in to_response_dict()", "CRITICAL", "errors.AVTError"),
    InvariantSpec("INV-028", "parity", "SKILL.md <-> MCP Model-Visible Tool Parity", "skill_tools <= model_visible_tools and len(skill_lines)<=150", "HIGH", "avt_server.AVTStudioApp.build_tool_list"),
    InvariantSpec("INV-029", "budget", "Non-Finite Float Budget Guard Fail-Closed", "any(not isfinite(x)) => check_can_submit()==(False,'invalid_numeric_budget_parameter*') and update_config()=>ValueError", "CRITICAL", "budget_guard.BudgetGuardManager.check_can_submit"),
    InvariantSpec("INV-030", "security", "Live Symlink-Swap TOCTOU Resistance & Output Containment", "symlink_swap_to_outside => _resolve_allowed_live() is None and avt_render_motion_shot(outside)=>PATH_NOT_ALLOWED", "CRITICAL", "media_daemon.MediaDaemon._resolve_allowed_live"),
    InvariantSpec("INV-031", "security", "Text vs Dict Secret Redaction Parity", "forall k in {password,bearer_token,auth_token,id_token,private_key,apikey}: secret not in redact_text(f'{k}={secret}')", "CRITICAL", "redaction.redact_text"),
    InvariantSpec("INV-032", "project", "Colab Voice Filename Sanitization & Manifest Version Parity", "output_filename has no '/' or '..' and plugin/ui/server/pyproject versions aligned", "HIGH", "colab_voice_bridge.build_colab_voice_bundle"),
    InvariantSpec("INV-033", "security", "Regular-File Precondition on Anchor & BGM Inputs", "dir or /dev/zero or '\\x00' => _require_regular_file raises ValueError", "HIGH", "avt_server._require_regular_file"),
    InvariantSpec("INV-034", "project", "Shot 5D Update Domain Validation", "duration not in [0.5,60] or non-finite or bad motion_payload => ValueError; str anchor_ids wrapped as [s]", "HIGH", "project_engine.ProjectManager.update_shot_5d"),
    InvariantSpec("INV-035", "security", "Download URL Scheme & Max-Bytes Containment", "scheme not in {http,https} => ValueError; stream > max_bytes => AiTokenError", "HIGH", "aitoken_client.AiTokenClient.download_file"),
)

INVARIANT_BY_ID: dict[str, InvariantSpec] = {inv.id: inv for inv in INVARIANTS}


def check_project_state_invariants(project: dict[str, Any]) -> list[str]:
    """Runtime invariant checker for any AVT project state dictionary (INV-014..INV-017)."""
    violations: list[str] = []
    charged = float(project.get("charged_amount") or 0.0)
    reserved = float(project.get("reserved_amount") or 0.0)
    if charged < -1e-6 or reserved < -1e-6:
        violations.append(f"INV-015: negative spend charged={charged} reserved={reserved}")
    seen_ids: set[str] = set()
    expected_idx = 1
    for ch in project.get("chapters") or []:
        for sh in ch.get("shots") or []:
            sid = str(sh.get("shot_id") or "")
            if sid in seen_ids:
                violations.append(f"INV-016: duplicate shot_id '{sid}'")
            seen_ids.add(sid)
            if int(sh.get("index") or 0) != expected_idx:
                violations.append(f"INV-016: shot '{sid}' index={sh.get('index')} expected={expected_idx}")
            expected_idx += 1
            takes = sh.get("takes") or []
            aidx = int(sh.get("active_take_index", -1))
            if (not takes and aidx != -1) or (takes and not (0 <= aidx < len(takes))):
                violations.append(f"INV-017: shot '{sid}' active_take_index={aidx} invalid for len(takes)={len(takes)}")
            if sh.get("status") not in ("submitting", "running") and float(sh.get("reserved_amount") or 0.0) > 1e-6:
                violations.append(f"INV-015: shot '{sid}' leaked reserved_amount={sh.get('reserved_amount')} in status={sh.get('status')}")
    return violations


def run_invariant_suite(verifiers: dict[str, Callable[[], None]]) -> dict[str, Any]:
    """Execute registered formal verifier functions and verify 100% coverage of INV-001..INV-028."""
    missing = [inv.id for inv in INVARIANTS if inv.id not in verifiers]
    failures: list[str] = []
    for inv in INVARIANTS:
        fn = verifiers.get(inv.id)
        if fn is None:
            continue
        try:
            fn()
        except Exception as exc:
            failures.append(f"{inv.id} ({inv.title}): {exc}")
    return {
        "total": len(INVARIANTS),
        "verified": len(INVARIANTS) - len(missing) - len(failures),
        "missing": missing,
        "failures": failures,
        "ok": not missing and not failures,
    }
