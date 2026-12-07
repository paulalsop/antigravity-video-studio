"""Formal verification gate executing all 28 invariants INV-001 .. INV-028 from server/invariants.py."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

from aitoken_client import AiTokenError, crop_image_for_aspect, make_idempotency_key, prepare_video_request_payload
from auth_store import AuthStore, BrowserAuthManager, _is_allowed_callback_origin, detect_station_from_key
from avt_server import AVTStudioApp
from budget_guard import BudgetGuardManager, summarize_cost_ledger
from composer import (
    SubtitleSegment,
    _format_ass_time,
    _format_srt_time,
    _format_vtt_time,
    paginate_subtitle_segments,
)
from errors import AVTError, classify_exception
from invariants import INVARIANTS, check_project_state_invariants, run_invariant_suite
from media_daemon import MediaDaemon, _is_allowed_media_origin, _sanitize_filename
from motion_renderer import clamp, ease_out_cubic, lerp_color, load_font, resolve_dimensions, wrap_text
from project_engine import ProjectManager, normalize_shot_dict, slugify, validate_storyboard
from redaction import redact_obj, redact_text


def test_formal_invariants_inv001_through_inv028(tmp_path: Path) -> None:
    """Verify 100% of INV-001..INV-028 registered in server/invariants.py."""

    def v_inv001() -> None:
        secrets = ["sk-cn-abcdef1234567890", "sk-global9876543210", "tok_live_9876543210"]
        text = f"Bearer {secrets[2]} key={secrets[0]} ?api_key={secrets[1]} x_{secrets[0]}"
        scrubbed = redact_text(text)
        for s in secrets:
            assert s not in scrubbed
        obj = {"api_key": secrets[0], "nested": [{"authorization": f"Bearer {secrets[2]}", "url": f"https://x?token={secrets[1]}"}]}
        dumped = json.dumps(redact_obj(obj))
        for s in secrets:
            assert s not in dumped

    def v_inv002() -> None:
        samples = [
            "Authorization: Bearer abcdef1234567890",
            "https://cn.aitoken.tools/?api_key=secret123456&x=1",
            "prefix_sk-cn-1234567890_suffix",
            "plain text without secrets",
        ]
        for s in samples:
            once = redact_text(s)
            assert redact_text(once) == once

    def v_inv003() -> None:
        md = MediaDaemon(tmp_path / "inv003_data")
        inside = tmp_path / "inv003_data" / "ok.txt"
        inside.write_text("ok", encoding="utf-8")
        assert md._is_path_allowed(inside, raw_input=str(inside))
        assert not md._is_path_allowed(inside, raw_input=str(inside) + "\x00.png")
        assert not md._is_path_allowed(inside, raw_input=str(tmp_path / "inv003_data" / ".." / "escape.txt"))
        assert not md._is_path_allowed(Path("/etc/hosts"), raw_input="/etc/hosts")

    def v_inv004() -> None:
        for raw in ("", ".", "..", "../../../etc/passwd", "a/b\\c\x00d.png", "x" * 300, "...hidden"):
            s = _sanitize_filename(raw)
            assert 1 <= len(s) <= 180
            assert s not in (".", "..")
            assert "/" not in s and "\\" not in s and "\x00" not in s

    def v_inv005() -> None:
        for evil in ("https://evil.example", "http://127.0.0.1.evil.com", "https://aitoken.tools.evil.com"):
            assert not _is_allowed_media_origin(evil)
            assert not _is_allowed_callback_origin(evil)
        assert _is_allowed_media_origin("null")
        assert _is_allowed_callback_origin("https://cn.aitoken.tools")

    def v_inv006() -> None:
        store = AuthStore(tmp_path / "inv006_auth")
        store.save_api_key("sk-cn-private0600testkey")
        mode = stat.S_IMODE(os.stat(store.credentials_path).st_mode)
        assert mode == 0o600

    def v_inv007() -> None:
        assert detect_station_from_key("sk-cn-1234567890") == "cn"
        assert detect_station_from_key("sk-1234567890abcdef") == "global"

    def v_inv008() -> None:
        store = AuthStore(tmp_path / "inv008_auth")
        mgr = BrowserAuthManager(store)
        try:
            sess = mgr.start_session("cn", ttl_seconds=30)
            state = parse_qs(urlparse(sess["auth_url"]).query)["state"][0]
            # Bad state -> 403
            req_bad = Request(
                sess["callback_url"],
                data=json.dumps({"state": "wrong_state", "api_key": "sk-cn-testkey12345"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urlopen(req_bad, timeout=3)
                raise AssertionError("expected 403")
            except HTTPError as e:
                code = e.code
                e.close()
                assert code == 403
            # Valid once -> 200
            req_ok = Request(
                sess["callback_url"],
                data=json.dumps({"state": state, "api_key": "sk-cn-testkey12345"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req_ok, timeout=3) as resp:
                assert resp.status == 200
            # Replay -> 409 (or socket closed)
            try:
                with urlopen(req_ok, timeout=3):
                    raise AssertionError("replay must fail")
            except HTTPError as e:
                code = e.code
                e.close()
                assert code == 409
            except OSError:
                pass
        finally:
            mgr.close_all()

    def v_inv009() -> None:
        store = AuthStore(tmp_path / "inv009_auth")
        for bad in ("", "short", "sk-cn-has space", "sk-cn-tab\tkey", "sk-cn-nl\nkey"):
            try:
                store.save_api_key(bad)
                raise AssertionError(f"should reject {bad!r}")
            except ValueError:
                pass

    def v_inv010() -> None:
        bgm = BudgetGuardManager(tmp_path / "inv010_b")
        assert bgm.estimate_shot_cost({"kind": "motion_card", "duration": 20}) == 0.0
        for model in ("seedance-2.5", "seedance-2.0", "seedance-flash", "wan-3.0"):
            c480 = bgm.estimate_shot_cost({"kind": "ai_video", "model": model, "duration": 6, "draft": True})
            c720 = bgm.estimate_shot_cost({"kind": "ai_video", "model": model, "duration": 6, "resolution": "720p"})
            c1080 = bgm.estimate_shot_cost({"kind": "ai_video", "model": model, "duration": 6, "resolution": "1080p"})
            assert 0 <= c480 <= c720 <= c1080
            c12 = bgm.estimate_shot_cost({"kind": "ai_video", "model": model, "duration": 12, "resolution": "720p"})
            assert c720 <= c12

    def v_inv011() -> None:
        bgm = BudgetGuardManager(tmp_path / "inv011_b")
        bgm.update_config(min_balance_floor_cny=25.0)
        ok, reason = bgm.check_can_submit(
            available_balance=26.0, project_spent=0.0, project_reserved=0.0, project_budget=100.0, estimated_next_cost=2.0
        )
        assert not ok and reason and "min_balance_floor_reached" in reason

    def v_inv012() -> None:
        bgm = BudgetGuardManager(tmp_path / "inv012_b")
        ok, reason = bgm.check_can_submit(
            available_balance=500.0, project_spent=18.0, project_reserved=1.5, project_budget=20.0, estimated_next_cost=1.0
        )
        assert not ok and reason and "project_budget_exceeded" in reason

    def v_inv013() -> None:
        bgm = BudgetGuardManager(tmp_path / "inv013_b")
        ok, reason = bgm.check_can_submit(
            available_balance=500.0, project_spent=0.0, project_reserved=0.0, project_budget=100.0, estimated_next_cost=1.0, total_chapters=2
        )
        assert not ok and reason and "pilot_gate_required" in reason

    def v_inv014() -> None:
        proj = {
            "budget_limit": 50.0,
            "cost_ledger": [
                {"operation": "ai_video", "model": "seedance-2.5", "shot_id": "s01", "amount": 0.25, "is_draft": True, "simulated": False},
                {"operation": "draft_upgrade", "model": "seedance-2.5", "shot_id": "s01", "amount": 1.25, "is_draft": False, "simulated": False},
                {"operation": "image_anchor", "model": "seedream-5.5", "amount": 0.15, "is_draft": False, "simulated": False},
                {"operation": "animatic_dry_run", "model": "code:animatic", "amount": 99.0, "is_draft": False, "simulated": True},
            ],
        }
        s = summarize_cost_ledger(proj)
        assert abs(s["total_charged"] - (s["draft_charged"] + s["final_hd_charged"] + s["image_anchor_charged"])) <= 1e-3
        assert s["total_charged"] == 1.65

    def v_inv015() -> None:
        pm = ProjectManager(tmp_path / "inv015_pm", default_projects_root=tmp_path / "inv015_p")
        proj, _ = pm.create_or_update_project(
            title="Inv15",
            chapters=[{"chapter_id": "ch01", "title": "Ch1", "shots": [{"shot_id": "s01", "title": "S1", "kind": "ai_video"}]}],
        )
        assert check_project_state_invariants(proj) == []
        proj["chapters"][0]["shots"][0]["reserved_amount"] = 1.5
        assert any("INV-015" in v for v in check_project_state_invariants(proj))

    def v_inv016() -> None:
        pm = ProjectManager(tmp_path / "inv016_pm", default_projects_root=tmp_path / "inv016_p")
        proj, pdir = pm.create_or_update_project(
            title="Inv16",
            chapters=[
                {
                    "chapter_id": "ch01",
                    "title": "Ch1",
                    "shots": [{"shot_id": f"s0{i}", "title": f"S{i}", "kind": "ai_video"} for i in range(1, 5)],
                }
            ],
        )
        # Even with duplicate IDs in ordered_shot_ids, reorder must remain a strict bijection
        reord, _ = pm.reorder_shots(str(pdir), chapter_id="ch01", ordered_shot_ids=["s03", "s03", "s01", "unknown"])
        ids = [s["shot_id"] for s in reord["chapters"][0]["shots"]]
        assert sorted(ids) == ["s01", "s02", "s03", "s04"] and len(ids) == 4
        assert check_project_state_invariants(reord) == []

    def v_inv017() -> None:
        s0 = normalize_shot_dict({"shot_id": "a"}, chapter_id="ch01", index=1)
        assert s0["active_take_index"] == -1
        s1 = normalize_shot_dict({"shot_id": "b", "takes": [{"take_number": 1}, {"take_number": 2}]}, chapter_id="ch01", index=2)
        assert 0 <= s1["active_take_index"] < len(s1["takes"])

    def v_inv018() -> None:
        try:
            prepare_video_request_payload(prompt="test", reference_audio_asset_id="aud_1")
            raise AssertionError("must require visual input")
        except ValueError as e:
            assert "requires_visual_input" in str(e)
        bgm = BudgetGuardManager(tmp_path / "inv018_b")
        val = validate_storyboard(
            {
                "aspect_ratio": "16:9",
                "anchors": [{"anchor_id": "a1", "asset_type": "audio"}],
                "chapters": [{"chapter_id": "ch01", "shots": [{"shot_id": "s1", "kind": "ai_video", "duration": 5, "anchor_ids": ["a1"]}]}],
            },
            budget_guard=bgm,
        )
        assert not val["valid"] and any(e["code"] == "REQUIRES_VISUAL_INPUT" for e in val["blocking_errors"])

    def v_inv019() -> None:
        k1 = make_idempotency_key("proj", "s01", 1, "draft")
        k2 = make_idempotency_key("proj", "s01", 1, "draft")
        k3 = make_idempotency_key("proj", "s01", 2, "draft")
        assert k1 == k2 and k1 != k3 and re.fullmatch(r"avt-[0-9a-f]{28}", k1)

    def v_inv020() -> None:
        root = (tmp_path / "inv020_root").resolve()
        root.mkdir(parents=True, exist_ok=True)
        for title in ("", "...", "../../etc/passwd", "///", "鸡兔同笼 60s!"):
            sl = slugify(title)
            assert sl and not sl.startswith(".")
            assert (root / sl).resolve().is_relative_to(root)

    def v_inv021() -> None:
        tiny = tmp_path / "tiny.png"
        Image.new("RGB", (80, 120), (30, 80, 160)).save(tiny)
        for mode in ("crop", "blur_pad"):
            out = crop_image_for_aspect(tiny, "16:9", mode=mode, output_path=tmp_path / f"out_{mode}.png")
            with Image.open(out) as im:
                w, h = im.size
                assert min(w, h) >= 300 and max(w, h) <= 6000 and w % 2 == 0 and h % 2 == 0

    def v_inv022() -> None:
        txt = "这是一段用于检验自动分页不变量的超长中文口播台词，包含EnglishWords2026与多种标点！请问总共分成几页？"
        pages = paginate_subtitle_segments([SubtitleSegment(0.0, 10.0, txt)], is_vertical=True)
        assert len(pages) >= 2
        for i, p in enumerate(pages):
            assert p.start < p.end
            if i > 0:
                assert p.start >= pages[i - 1].start
        assert "".join("".join(p.text for p in pages).split()) == "".join(txt.split())

    def v_inv023() -> None:
        assert _format_srt_time(-5.0) == "00:00:00,000"
        assert _format_vtt_time(-1.0) == "00:00:00.000"
        assert _format_ass_time(-2.0) == "0:00:00.00"
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2},\d{3}", _format_srt_time(3723.456))
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2}\.\d{3}", _format_vtt_time(3723.456))
        assert re.fullmatch(r"\d+:\d{2}:\d{2}\.\d{2}", _format_ass_time(3723.456))

    def v_inv024() -> None:
        assert clamp(-5.0) == 0.0 and clamp(5.0) == 1.0
        assert ease_out_cubic(0.0) == 0.0 and ease_out_cubic(1.0) == 1.0
        rgb = lerp_color((0, 0, 0), (255, 255, 255), 1.5)
        assert all(0 <= c <= 255 for c in rgb)
        draw = ImageDraw.Draw(Image.new("RGBA", (64, 64)))
        src = "Antigravity 数学公式 F=ma 渲染验证"
        lines = wrap_text(draw, src, load_font(24), 180)
        assert "".join("".join(lines).split()) == "".join(src.split())

    def v_inv025() -> None:
        for ar in ("16:9", "9:16", "21:9", "1:1", "unknown"):
            for res in ("480p", "720p", "1080p", "custom"):
                w, h = resolve_dimensions(ar, res)
                assert w > 0 and h > 0 and w % 2 == 0 and h % 2 == 0

    def v_inv026() -> None:
        req = {"ok", "error_code", "message", "error", "retryable", "fix_hint", "next_action"}
        for exc in (ValueError("bad"), KeyError("s99"), FileNotFoundError("no file"), RuntimeError("min_balance_floor_reached")):
            d = classify_exception(exc).to_response_dict()
            assert d["ok"] is False and req <= set(d.keys())

    def v_inv027() -> None:
        secret = "sk-cn-supersecret99887766"
        e1 = AVTError("TEST", f"failed with {secret}", details={"api_key": secret})
        e2 = AiTokenError(f"Bearer {secret}", payload={"authorization": f"Bearer {secret}"})
        assert secret not in str(e1) and secret not in json.dumps(e1.to_response_dict())
        assert secret not in str(e2) and secret not in json.dumps(e2.payload)

    def v_inv028() -> None:
        repo_root = Path(__file__).resolve().parent.parent.parent
        app = AVTStudioApp(data_dir=tmp_path / "inv028_d", projects_root=tmp_path / "inv028_p", start_media_daemon=False)
        try:
            vis_tools = {
                t.name
                for t in app.build_tool_list()
                if ((t.model_dump(by_alias=True).get("_meta") or {}).get("ui") or {}).get("visibility") in (None, ["model", "app"])
            }
            skill_txt = (repo_root / "skills" / "avt" / "SKILL.md").read_text(encoding="utf-8")
            assert len(skill_txt.splitlines()) <= 150
            assert "FFMPEG_NOT_FOUND" not in skill_txt
            mentioned = set(re.findall(r"`(avt_[a-z0-9_]+|open_video_studio)`", skill_txt))
            assert mentioned <= vis_tools
        finally:
            app.close()

    def v_inv029() -> None:
        bg = BudgetGuardManager(tmp_path / "inv029")
        for bad in (float("nan"), float("inf"), float("-inf")):
            ok, reason = bg.check_can_submit(
                available_balance=100.0, project_spent=0.0, project_reserved=0.0,
                project_budget=50.0, estimated_next_cost=bad,
            )
            assert not ok and reason and reason.startswith("invalid_numeric_budget_parameter")
            try:
                bg.update_config(min_balance_floor=bad)
                raise AssertionError("NaN/Inf floor must raise ValueError")
            except ValueError:
                pass

    def v_inv030() -> None:
        import asyncio
        droot = tmp_path / "inv030_data"
        proot = tmp_path / "inv030_proj"
        outside = tmp_path / "inv030_secret.txt"
        outside.write_text("TOP_SECRET", encoding="utf-8")
        md = MediaDaemon(droot, allowed_roots=[proot])
        proot.mkdir(parents=True, exist_ok=True)
        victim = proot / "clip.mp4"
        victim.write_bytes(b"safe")
        assert md._is_path_allowed(victim, raw_input=str(victim)) is True
        victim.unlink()
        victim.symlink_to(outside)
        # Live resolver MUST reject immediate symlink swap even within 0.5s TTL window
        assert md._resolve_allowed_live(str(victim)) is None
        app = AVTStudioApp(data_dir=droot, projects_root=proot, start_media_daemon=False)
        try:
            res = asyncio.run(app.handle_tool_call("avt_render_motion_shot", {"output_path": str(tmp_path / "escape.mp4")}))
            payload = json.loads(res[0].text)
            assert payload["ok"] is False and payload["error_code"] == "PATH_NOT_ALLOWED"
        finally:
            app.close()

    def v_inv031() -> None:
        secret = "SuperSecretValue987654"
        for k in ("password", "bearer_token", "auth_token", "id_token", "private_key", "apikey"):
            scrubbed = redact_text(f"{k}={secret}")
            assert secret not in scrubbed, f"leaked {k}"
            assert redact_text(scrubbed) == scrubbed

    def v_inv032() -> None:
        from colab_voice_bridge import build_colab_voice_bundle
        proj = {"project_id": "p", "title": "t", "chapters": [{"chapter_id": "c1", "shots": [{"shot_id": "../../evil/shot", "dialogue": "你好世界", "duration": 4}]}]}
        bundle = build_colab_voice_bundle(project=proj, reference_audio_filename="ref.wav")
        fname = bundle["manifest"]["lines"][0]["output_filename"]
        assert "/" not in fname and ".." not in fname and fname.endswith("_voice.wav")
        repo_root = Path(__file__).resolve().parent.parent.parent
        p_ver = json.loads((repo_root / "plugin.json").read_text(encoding="utf-8"))["version"]
        u_ver = json.loads((repo_root / "ui" / "package.json").read_text(encoding="utf-8"))["version"]
        from avt_server import SERVER_VERSION
        assert p_ver == u_ver == SERVER_VERSION

    def v_inv033() -> None:
        from avt_server import _require_regular_file
        for bad in (str(tmp_path), "/dev/zero", "bad\x00path.png"):
            try:
                _require_regular_file(bad, "test")
                raise AssertionError(f"must reject {bad!r}")
            except ValueError:
                pass
        ok_f = tmp_path / "ok.txt"
        ok_f.write_text("hi", encoding="utf-8")
        assert _require_regular_file(str(ok_f), "test") == ok_f.resolve()

    def v_inv034() -> None:
        pm = ProjectManager(tmp_path / "inv034_d", default_projects_root=tmp_path / "inv034_p")
        _, pdir = pm.create_or_update_project(
            title="upd", chapters=[{"chapter_id": "c1", "title": "C1", "shots": [{"shot_id": "s1", "title": "S1", "kind": "ai_video", "duration": 5}]}]
        )
        for bad_u in ({"duration": -2}, {"duration": float("nan")}, {"duration": 120}, {"motion_payload": "not-dict"}, {"anchor_ids": 123}):
            try:
                pm.update_shot_5d(str(pdir), "s1", bad_u)
                raise AssertionError(f"must reject {bad_u}")
            except ValueError:
                pass
        upd = pm.update_shot_5d(str(pdir), "s1", {"anchor_ids": "anc_hero", "duration": 8.5})
        assert upd["anchor_ids"] == ["anc_hero"] and upd["duration"] == 8.5

    def v_inv035() -> None:
        import asyncio
        import httpx
        from aitoken_client import AiTokenClient, AiTokenError
        st = AuthStore(tmp_path / "inv035_auth")
        transport = httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 2048))
        cli = AiTokenClient(st, transport=transport)
        try:
            asyncio.run(cli.download_file("file:///etc/passwd", tmp_path / "out.bin"))
            raise AssertionError("must reject file://")
        except ValueError:
            pass
        try:
            asyncio.run(cli.download_file("https://example.com/big.mp4", tmp_path / "big.mp4", max_bytes=512))
            raise AssertionError("must reject oversized stream")
        except AiTokenError:
            pass
        assert not (tmp_path / "big.mp4").exists()

    verifiers = {f"INV-{i:03d}": locals()[f"v_inv{i:03d}"] for i in range(1, len(INVARIANTS) + 1)}
    report = run_invariant_suite(verifiers)
    assert report["ok"], f"Invariant failures={report['failures']} missing={report['missing']}"
    assert report["verified"] == len(INVARIANTS) == 35
