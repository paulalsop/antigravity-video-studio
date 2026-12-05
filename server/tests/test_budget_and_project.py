"""Tests for BudgetGuard, ProjectEngine resumability, Takes preservation, chaining & Colab voice bridge."""

from __future__ import annotations

import json
from pathlib import Path

from aitoken_client import AiTokenClient
from budget_guard import BudgetGuardManager
from colab_voice_bridge import bind_voice_results_to_project, build_colab_voice_bundle
from project_engine import ProjectManager
from tests.conftest import MockAiTokenGateway, make_real_wav


def test_budget_guardrails_floor_cap_and_pilot_gate(tmp_path: Path) -> None:
    guard = BudgetGuardManager(tmp_path / "data")
    guard.update_config(
        min_balance_floor=20.0,
        default_project_budget=15.0,
        require_pilot_for_long_projects=True,
        currency="CNY",
    )

    # 1. Pilot gate blocks multi-chapter non-pilot run
    ok, reason = guard.check_can_submit(
        available_balance=200.0,
        project_spent=0.0,
        project_reserved=0.0,
        project_budget=50.0,
        estimated_next_cost=1.0,
        is_pilot=False,
        pilot_approved=False,
        total_chapters=3,
        total_ai_shots=10,
    )
    assert ok is False and "pilot_gate_required" in str(reason)

    # 2. Account balance floor triggers pause
    ok2, reason2 = guard.check_can_submit(
        available_balance=20.5,
        project_spent=0.0,
        project_reserved=0.0,
        project_budget=50.0,
        estimated_next_cost=1.0,
        is_pilot=True,
    )
    assert ok2 is False and "min_balance_floor_reached" in str(reason2)

    # 3. Single-project cap triggers pause
    ok3, reason3 = guard.check_can_submit(
        available_balance=200.0,
        project_spent=12.0,
        project_reserved=2.5,
        project_budget=15.0,
        estimated_next_cost=1.0,
        is_pilot=True,
    )
    assert ok3 is False and "project_budget_exceeded" in str(reason3)

    # 4. Zero-cost motion card is always permitted
    ok4, _ = guard.check_can_submit(
        available_balance=0.0,
        project_spent=99.0,
        project_reserved=0.0,
        project_budget=10.0,
        estimated_next_cost=0.0,
    )
    assert ok4 is True


async def test_project_resume_takes_upgrade_and_chaining(
    mock_client: AiTokenClient,
    mock_gateway: MockAiTokenGateway,
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    guard = BudgetGuardManager(data_dir)
    pm = ProjectManager(data_dir, default_projects_root=tmp_path / "avt-projects")

    proj, pdir = pm.create_or_update_project(
        title="Boss Awakening CG",
        track="game_cg",
        aspect_ratio="16:9",
        resolution="720p",
        budget_limit=30.0,
        chapters=[
            {
                "chapter_id": "ch01",
                "title": "Act I",
                "shots": [
                    {
                        "shot_id": "s01",
                        "title": "Boss Charge",
                        "kind": "ai_video",
                        "duration": 5,
                        "model": "seedance-2.5",
                        "draft": True,
                        "action_prompt": "Boss raises obsidian greatsword",
                        "dialogue": "颤抖吧，凡人！",
                    },
                    {
                        "shot_id": "s02",
                        "title": "Chained Slash",
                        "kind": "ai_video",
                        "duration": 5,
                        "model": "seedance-2.5",
                        "draft": True,
                        "chain_from_previous_last_frame": True,
                        "action_prompt": "Continues slash creating shockwave",
                        "dialogue": "",
                    },
                    {
                        "shot_id": "s03",
                        "title": "Chapter Card",
                        "kind": "motion_card",
                        "duration": 1.2,
                        "motion_template": "cinematic_title",
                        "motion_payload": {"title": "苍穹坠落", "subtitle": "深渊领主"},
                    },
                ],
            }
        ],
    )

    est = guard.estimate_project_cost(proj, currency="CNY")
    assert est["ai_shots_count"] == 2
    assert est["motion_card_shots_count"] == 1

    # Run all shots (chaining s01 -> s02 + motion card s03)
    res = await pm.run_shots(
        project_id_or_dir=str(pdir),
        client=mock_client,
        budget_guard=guard,
        available_balance=186.4,
        poll_interval=0.01,
    )
    assert res["executed"] == 3
    assert all(r["status"] == "succeeded" for r in res["results"])

    # Verify s02 automatically used s01's last frame with ratio="adaptive"
    vid_posts = [r for r in mock_gateway.requests if r["method"] == "POST" and r["path"].endswith("/videos/generations")]
    assert len(vid_posts) == 2
    assert vid_posts[1]["json"]["mode"] == "first_frame"
    assert vid_posts[1]["json"]["ratio"] == "adaptive"
    assert vid_posts[1]["json"]["first_frame_asset_id"]

    # Checkpoint resume: second run skips all 3 without calling upstream again
    res2 = await pm.run_shots(
        project_id_or_dir=str(pdir),
        client=mock_client,
        budget_guard=guard,
        available_balance=186.4,
        poll_interval=0.01,
    )
    assert all(r["status"] == "skipped_resumed" for r in res2["results"])
    assert len([r for r in mock_gateway.requests if r["method"] == "POST" and r["path"].endswith("/videos/generations")]) == 2

    # Reroll s01 preserves Take 1 and appends Take 2; select_take switches cleanly
    proj_loaded, _ = pm.load_project(str(pdir))
    _, s01, _ = pm.find_shot(proj_loaded, "s01")
    reroll = await pm.execute_single_shot(
        project=proj_loaded,
        project_dir=pdir,
        shot=s01,
        previous_shot=None,
        client=mock_client,
        budget_guard=guard,
        available_balance=186.4,
        force_reroll=True,
        poll_interval=0.01,
    )
    assert reroll["status"] == "succeeded"
    assert len(s01["takes"]) == 2
    assert s01["active_take_index"] == 1

    switched = pm.select_take(str(pdir), "s01", 1)
    assert switched["active_take_index"] == 0

    # Upgrade draft Take 1 -> 1080p via draft_task_id
    up = await pm.upgrade_draft_shot(
        project_id_or_dir=str(pdir),
        shot_id="s01",
        client=mock_client,
        budget_guard=guard,
        available_balance=186.4,
        poll_interval=0.01,
    )
    assert up["status"] == "succeeded"
    assert up["take"]["resolution"] == "1080p"
    assert up["take"]["upgraded_from_take"] == 1
    assert up["take"]["is_draft"] is False

    # Colab voice bridge script generation + result manifest binding
    proj_latest, _ = pm.load_project(str(pdir))
    voice_bundle = build_colab_voice_bundle(
        project=proj_latest,
        reference_audio_filename="narrator_8s.wav",
        engine="cosyvoice2",
        output_dir=pdir / "assets" / "colab_voice",
    )
    assert voice_bundle["line_count"] == 1
    assert Path(voice_bundle["saved_files"]["script_path"]).exists()

    wav_dir = pdir / "assets" / "voice_out"
    wav_file = make_real_wav(wav_dir / "s01_voice.wav", duration=1.3)
    res_manifest = wav_dir / "voice_result_manifest.json"
    res_manifest.write_text(
        json.dumps({"tracks": [{"shot_id": "s01", "audio_file": wav_file.name, "duration_seconds": 1.3}]}),
        encoding="utf-8",
    )
    bound = bind_voice_results_to_project(proj_latest, res_manifest)
    assert bound["bound_shots"] == 1
    _, s01_bound, _ = pm.find_shot(proj_latest, "s01")
    assert Path(s01_bound["external_audio_path"]).exists()
