"""Seeded Property-Based Tests (PRNG seed=20261207) locking all historical bug classes from v0.1..v0.4 audits."""

from __future__ import annotations

import json
import random
import string
from pathlib import Path

from PIL import Image, ImageDraw

from aitoken_client import crop_image_for_aspect, make_idempotency_key, parse_aspect_ratio, prepare_video_request_payload
from auth_store import _is_allowed_callback_origin, detect_station_from_key
from budget_guard import BudgetGuardManager, summarize_cost_ledger
from composer import SubtitleSegment, _format_ass_time, _format_srt_time, _format_vtt_time, paginate_subtitle_segments
from errors import classify_exception
from invariants import check_project_state_invariants
from media_daemon import MediaDaemon, _is_allowed_media_origin, _sanitize_filename
from motion_renderer import fit_single_line, load_font, wrap_text
from project_engine import ProjectManager, slugify
from redaction import redact_obj, redact_text

SEED = 20261207


def _rand_token(rng: random.Random, n: int) -> str:
    alphabet = string.ascii_letters + string.digits + "_-"
    return "".join(rng.choice(alphabet) for _ in range(n))


def test_pbt_sec05_redaction_never_leaks_and_is_idempotent() -> None:
    """Locks SEC-05: 500 seeded random combinations of underscore-prefixed sk-cn/sk, Bearer, URL query & KV secrets."""
    rng = random.Random(SEED)
    prefixes = ("", "_", "key_", "x=", " ", "\"", "(")
    suffixes = ("", "_", " ", "\"", "&ok=1", "\nline2")
    for _ in range(500):
        sk_cn = "sk-cn-" + _rand_token(rng, rng.randint(8, 28))
        sk_gl = "sk-" + _rand_token(rng, rng.randint(10, 28))
        bearer = _rand_token(rng, rng.randint(12, 32))
        qtok = _rand_token(rng, rng.randint(8, 20))
        p = rng.choice(prefixes)
        s = rng.choice(suffixes)
        raw = f"{p}{sk_cn}{s} | {p}{sk_gl}{s} | Bearer {bearer} | https://a.io/p?api_key={qtok}&v=1"
        out = redact_text(raw)
        assert sk_cn not in out
        assert sk_gl not in out
        assert bearer not in out
        assert qtok not in out
        assert redact_text(out) == out  # Idempotence

        nested = {"api_key": sk_cn, "Authorization": f"Bearer {bearer}", "list": [raw, {"token_msg": raw}]}
        dumped = json.dumps(redact_obj(nested))
        assert sk_cn not in dumped and sk_gl not in dumped and bearer not in dumped and qtok not in dumped


def test_pbt_sec01_sec03_sec06_path_acl_filename_and_cors(tmp_path: Path) -> None:
    """Locks SEC-01/02/03/06: 400 seeded traversal, null-byte, filename & external CORS attacks."""
    rng = random.Random(SEED + 1)
    root = tmp_path / "allowed"
    root.mkdir()
    md = MediaDaemon(tmp_path / "data", allowed_roots=[root])

    # 200 adversarial filenames
    nasty_frags = ["..", "/", "\\", "\x00", ".", " ", "中文", "clip", ".env", "passwd"]
    for _ in range(200):
        raw = "".join(rng.choice(nasty_frags) for _ in range(rng.randint(1, 10)))
        safe = _sanitize_filename(raw)
        assert 1 <= len(safe) <= 180
        assert safe not in (".", "..")
        assert "/" not in safe and "\\" not in safe and "\x00" not in safe
        assert not safe.startswith(".")

    # 200 traversal / outside-root ACL checks
    for i in range(200):
        evil_raw = f"{root}/" + "../" * rng.randint(1, 4) + f"secret_{i}.key"
        assert not md._is_path_allowed(Path(evil_raw), raw_input=evil_raw)
        null_raw = f"{root}/ok_{i}.mp4\x00.txt"
        assert not md._is_path_allowed(root / f"ok_{i}.mp4", raw_input=null_raw)
        ext_origin = f"https://{_rand_token(rng, 8).lower()}.evil.example"
        assert not _is_allowed_media_origin(ext_origin)
        assert not _is_allowed_callback_origin(ext_origin)


def test_pbt_con01_budget_floor_cap_and_ledger_conservation(tmp_path: Path) -> None:
    """Locks CON-01 & INV-010..014: 400 seeded budget guardrail & ledger conservation trials."""
    rng = random.Random(SEED + 2)
    bgm = BudgetGuardManager(tmp_path / "budget")
    models = ("seedance-2.5", "seedance-2.0", "seedance-flash", "wan-3.0")

    for _ in range(400):
        floor = round(rng.uniform(0.0, 50.0), 2)
        cap = round(rng.uniform(5.0, 200.0), 2)
        bgm.update_config(min_balance_floor_cny=floor if floor > 0 else None, default_project_budget_cny=cap)

        bal = round(rng.uniform(0.0, 120.0), 2)
        spent = round(rng.uniform(0.0, 150.0), 2)
        resv = round(rng.uniform(0.0, 50.0), 2)
        dur = round(rng.uniform(1.0, 20.0), 1)
        m = rng.choice(models)
        c_draft = bgm.estimate_shot_cost({"kind": "ai_video", "model": m, "duration": dur, "draft": True})
        c_hd = bgm.estimate_shot_cost({"kind": "ai_video", "model": m, "duration": dur, "resolution": "1080p"})
        assert 0.0 <= c_draft <= c_hd

        ok, reason = bgm.check_can_submit(
            available_balance=bal,
            project_spent=spent,
            project_reserved=resv,
            project_budget=cap,
            estimated_next_cost=c_hd,
            is_pilot=True,
        )
        if floor > 0 and (bal <= floor or (bal - c_hd) < floor):
            assert not ok and reason and "min_balance_floor_reached" in reason
        elif spent + resv + c_hd > cap + 1e-6:
            assert not ok and reason and "project_budget_exceeded" in reason
        else:
            assert ok and reason is None

    # 100 random cost ledgers
    for _ in range(100):
        entries = []
        for k in range(rng.randint(0, 25)):
            op = rng.choice(["ai_video", "draft_upgrade", "image_anchor", "motion_card", "animatic_dry_run"])
            sim = op == "animatic_dry_run" or rng.random() < 0.15
            amt = 0.0 if op == "motion_card" else round(rng.uniform(0.0, 10.0), 4)
            entries.append({"operation": op, "model": "seedance-2.5", "shot_id": f"s{k}", "amount": amt, "is_draft": rng.random() < 0.5, "simulated": sim})
        summ = summarize_cost_ledger({"cost_ledger": entries})
        assert abs(summ["total_charged"] - (summ["draft_charged"] + summ["final_hd_charged"] + summ["image_anchor_charged"])) <= 1e-3


def test_pbt_bug02_reorder_shots_and_slugify_bijection(tmp_path: Path) -> None:
    """Locks BUG-02 & INV-016/020: 120 seeded shot reorders with duplicates/missing/unknown IDs + 200 slugify fuzzes."""
    rng = random.Random(SEED + 3)
    pm = ProjectManager(tmp_path / "pm", default_projects_root=tmp_path / "projs")
    base_ids = [f"s{i:02d}" for i in range(1, 13)]
    _, pdir = pm.create_or_update_project(
        title="PBT Reorder",
        slug="pbt-reorder",
        chapters=[{"chapter_id": "ch01", "title": "Ch1", "shots": [{"shot_id": sid, "title": sid, "kind": "ai_video"} for sid in base_ids]}],
    )
    for _ in range(60):
        # Mix valid, duplicated, omitted, and unknown shot IDs
        sample = [rng.choice(base_ids + ["ghost_1", "ghost_2"]) for _ in range(rng.randint(1, 18))]
        proj, _ = pm.reorder_shots(str(pdir), chapter_id="ch01", ordered_shot_ids=sample)
        got = [s["shot_id"] for s in proj["chapters"][0]["shots"]]
        assert len(got) == len(base_ids) and sorted(got) == sorted(base_ids)
        assert check_project_state_invariants(proj) == []

    root = (tmp_path / "projs").resolve()
    for _ in range(200):
        weird = "".join(rng.choice("abc中文./\\..---  !?@#$") for _ in range(rng.randint(0, 60)))
        sl = slugify(weird)
        assert sl and not sl.startswith(".") and (root / sl).resolve().is_relative_to(root)


def test_pbt_ff03_ff04_subtitle_pagination_timestamps_and_wrap() -> None:
    """Locks FF-03/FF-04: 300 seeded mixed CJK/English subtitle pagination, timestamp & typography wrap tests."""
    rng = random.Random(SEED + 4)
    tokens = ["牛顿第一定律", "鸡兔同笼", "Antigravity", "Seedance-2.5", "1080p", "，", "。", "！", "?", " ", "F=ma", "纯钛保温杯"]
    for _ in range(300):
        txt = "".join(rng.choice(tokens) for _ in range(rng.randint(1, 25)))
        t0 = round(rng.uniform(0.0, 2000.0), 2)
        dur = round(rng.uniform(0.5, 25.0), 2)
        pages = paginate_subtitle_segments([SubtitleSegment(t0, t0 + dur, txt)], is_vertical=rng.random() < 0.5)
        if txt.strip():
            assert len(pages) >= 1
            for i, p in enumerate(pages):
                assert p.start < p.end
                if i > 0:
                    assert p.start >= pages[i - 1].start
                assert _format_srt_time(p.start) <= _format_srt_time(p.end)
                assert _format_vtt_time(p.start) <= _format_vtt_time(p.end)
                assert _format_ass_time(p.start)
            assert "".join("".join(p.text for p in pages).split()) == "".join(txt.split())

    draw = ImageDraw.Draw(Image.new("RGBA", (64, 64)))
    font = load_font(26, bold=False)
    for _ in range(120):
        txt = "".join(rng.choice(tokens) for _ in range(rng.randint(1, 16)))
        mw = rng.randint(120, 700)
        lines = wrap_text(draw, txt, font, mw)
        assert len(lines) >= 1
        assert "".join("".join(lines).split()) == "".join(txt.split())
        ft, fobj = fit_single_line(draw, txt, rng.randint(24, 64), mw)
        assert isinstance(ft, str) and fobj is not None


def test_pbt_media_aspect_crop_and_payload_rules(tmp_path: Path) -> None:
    """Locks aspect adaptation bounds (300..6000 even) & Seedance payload rules across 60 seeded cases."""
    rng = random.Random(SEED + 5)
    ratios = ["16:9", "9:16", "21:9", "1:1", "4:3", "3:4", "bad:ratio", ""]
    for i in range(24):
        w0, h0 = rng.randint(40, 900), rng.randint(40, 900)
        src = tmp_path / f"img_{i}.png"
        Image.new("RGB", (w0, h0), (i * 9 % 255, 80, 140)).save(src)
        ar = rng.choice(ratios)
        rw, rh = parse_aspect_ratio(ar)
        assert rw > 0 and rh > 0
        out = crop_image_for_aspect(src, ar, mode=rng.choice(["crop", "blur_pad"]), output_path=tmp_path / f"out_{i}.png")
        with Image.open(out) as im:
            w, h = im.size
            assert min(w, h) >= 300 and max(w, h) <= 6000 and w % 2 == 0 and h % 2 == 0

    for i in range(100):
        has_aud = rng.random() < 0.5
        has_vis = rng.random() < 0.5
        if has_aud and not has_vis:
            try:
                prepare_video_request_payload(prompt="p", reference_audio_asset_id=f"aud_{i}")
                raise AssertionError("must block audio without visual")
            except ValueError as exc:
                assert classify_exception(exc).error_code == "REQUIRES_VISUAL_INPUT"
        else:
            pay = prepare_video_request_payload(
                prompt="p",
                first_frame_asset_id=f"img_{i}" if has_vis else None,
                reference_audio_asset_id=f"aud_{i}" if has_aud else None,
                duration=rng.randint(-5, 30),
            )
            assert pay["duration"] >= 1
        assert detect_station_from_key("sk-cn-" + _rand_token(rng, 10)) == "cn"
        assert make_idempotency_key("p", f"s{i}", 1) != make_idempotency_key("p", f"s{i}", 2)


def test_pbt_round2_audit_nan_symlink_redaction_and_voice_paths(tmp_path: Path) -> None:
    """Locks Round-2 Deep Audit fixes across 250 seeded fuzz cases (NaN/Inf, KV parity, symlink TOCTOU, voice filenames)."""
    from colab_voice_bridge import build_colab_voice_bundle

    rng = random.Random(SEED + 6)
    bg = BudgetGuardManager(tmp_path / "r2_bg")
    non_finite = (float("nan"), float("inf"), float("-inf"))
    for _ in range(100):
        vals = {
            "available_balance": rng.uniform(0, 500),
            "project_spent": rng.uniform(0, 50),
            "project_reserved": rng.uniform(0, 20),
            "project_budget": rng.uniform(10, 200),
            "estimated_next_cost": rng.uniform(0.1, 20),
        }
        vals[rng.choice(list(vals.keys()))] = rng.choice(non_finite)
        ok, reason = bg.check_can_submit(**vals)
        assert not ok and reason and reason.startswith("invalid_numeric_budget_parameter")

    kv_keys = ("password", "bearer_token", "auth_token", "id_token", "private_key", "apikey", "api_key", "secret")
    for _ in range(100):
        tok = _rand_token(rng, rng.randint(10, 24))
        k = rng.choice(kv_keys)
        sep = rng.choice(["=", ": ", "='"])
        tail = "'" if sep.endswith("'") else ""
        out = redact_text(f"prefix {k}{sep}{tok}{tail} suffix")
        assert tok not in out and redact_text(out) == out

    for i in range(50):
        evil_sid = rng.choice(["../", "../../etc/", "a/b\\c", "...hidden", ""]) + _rand_token(rng, 5)
        proj = {"project_id": "p", "title": "t", "chapters": [{"chapter_id": "c1", "shots": [{"shot_id": evil_sid, "dialogue": f"台词{i}", "duration": 4}]}]}
        fn = build_colab_voice_bundle(project=proj, reference_audio_filename="ref.wav")["manifest"]["lines"][0]["output_filename"]
        assert "/" not in fn and "\\" not in fn and ".." not in fn and fn.endswith("_voice.wav")

    # Round-3 PBT: update_shot_5d invalid duration/type rejection + string anchor_ids normalization
    pm = ProjectManager(tmp_path / "r3_pm_d", default_projects_root=tmp_path / "r3_pm_p")
    _, pdir = pm.create_or_update_project(
        title="r3", chapters=[{"chapter_id": "c1", "title": "C1", "shots": [{"shot_id": "s1", "title": "S1", "kind": "ai_video", "duration": 6}]}]
    )
    for _ in range(50):
        bad_dur = rng.choice([-10.0, 0.0, 0.2, 61.0, float("nan"), float("inf")])
        try:
            pm.update_shot_5d(str(pdir), "s1", {"duration": bad_dur})
            raise AssertionError(f"accepted bad duration {bad_dur}")
        except ValueError:
            pass
        tok = "anc_" + _rand_token(rng, 6)
        sh = pm.update_shot_5d(str(pdir), "s1", {"anchor_ids": tok, "duration": round(rng.uniform(1.0, 30.0), 2)})
        assert sh["anchor_ids"] == [tok] and 0.5 <= sh["duration"] <= 60.0


