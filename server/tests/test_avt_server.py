"""Tests for MCP Server tool registration, dynamic CSP resource metadata, and end-to-end tool calls."""

from __future__ import annotations

import json
from pathlib import Path

from aitoken_client import AiTokenClient
from avt_server import AVTStudioApp, UI_RESOURCE_URI, create_mcp_server
from tests.conftest import MockAiTokenGateway


def _parse_resp(contents: list) -> dict:
    return json.loads(contents[0].text)


async def test_mcp_tool_registration_and_ui_metadata(tmp_path: Path) -> None:
    app = AVTStudioApp(
        data_dir=tmp_path / "data",
        projects_root=tmp_path / "projects",
        start_media_daemon=True,
    )
    try:
        tools = app.build_tool_list()
        by_name = {t.name: t for t in tools}

        # Verify all required Model-visible tools exist
        required_model_tools = {
            "open_video_studio",
            "avt_list_projects",
            "avt_doctor",
            "avt_status",
            "avt_login",
            "avt_guardrails",
            "avt_create_project",
            "avt_validate_storyboard",
            "avt_prepare_anchor",
            "avt_update_shot",
            "avt_render_motion_shot",
            "avt_preview_animatic",
            "avt_run_shots",
            "avt_cancel_run",
            "avt_upgrade_draft",
            "avt_extract_frame",
            "avt_compose_video",
            "avt_cost_ledger",
            "avt_colab_voice_script",
        }
        assert required_model_tools.issubset(by_name.keys())

        # Verify all required APP_ONLY UI tools exist and are hidden from LLM
        required_app_tools = {
            "app_save_api_key",
            "app_switch_station",
            "app_start_browser_auth",
            "app_poll_browser_auth",
            "app_logout",
            "app_refresh_studio",
            "app_reroll_shot",
            "app_upgrade_draft_shot",
            "app_compose_project",
            "app_update_guardrails",
        }
        assert required_app_tools.issubset(by_name.keys())
        for name in required_app_tools:
            dumped = by_name[name].model_dump(by_alias=True)
            assert dumped["_meta"]["ui"]["visibility"] == ["app"]
            assert dumped["_meta"]["ui"]["resourceUri"] == UI_RESOURCE_URI

        # Verify PANE_UI and INLINE_UI surface declarations
        pane_dump = by_name["open_video_studio"].model_dump(by_alias=True)
        assert pane_dump["_meta"]["ui"]["surfaces"] == ["aux_pane", "global"]

        login_dump = by_name["avt_login"].model_dump(by_alias=True)
        assert login_dump["_meta"]["ui"]["surfaces"] == ["inline"]

        # Verify dynamic CSP includes media_daemon origin
        csp = app.get_ui_resource_meta()["ui"]["csp"]
        assert app.media_daemon.origin in csp["connectDomains"]
        assert app.media_daemon.origin in csp["resourceDomains"]

        # Verify MCP Server registers resource & tool handlers cleanly
        srv = create_mcp_server(app)
        assert srv.name == "avt"
        # Verify built ui/dist/app.html can be served with dynamic CSP metadata
        if hasattr(srv, "get_request_handler"):
            list_res_entry = srv.get_request_handler("resources/list")
            read_res_entry = srv.get_request_handler("resources/read")
            list_tools_entry = srv.get_request_handler("tools/list")
            assert list_res_entry is not None
            assert read_res_entry is not None
            assert list_tools_entry is not None
            res_list = await list_res_entry.handler(None, None)
            assert str(res_list.resources[0].uri) == UI_RESOURCE_URI
            read_out = await read_res_entry.handler(None, type("P", (), {"uri": UI_RESOURCE_URI})())
            dumped_c = read_out.contents[0].model_dump(by_alias=True)
            assert dumped_c["mimeType"] == "text/html;profile=mcp-app"
            assert app.media_daemon.origin in dumped_c["_meta"]["ui"]["csp"]["connectDomains"]
            assert "Antigravity Video Studio" in dumped_c["text"]
            tools_res = await list_tools_entry.handler(None, None)
            assert len(tools_res.tools) >= 24
    finally:
        app.close()


async def test_mcp_end_to_end_tool_workflow_zero_secret_leak(
    mock_gateway: MockAiTokenGateway,
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    app = AVTStudioApp(
        data_dir=data_dir,
        projects_root=tmp_path / "projects",
        start_media_daemon=True,
    )
    app.client = AiTokenClient(app.auth_store, cache_dir=data_dir, transport=mock_gateway.transport())

    try:
        # 1. Save API key via APP_ONLY tool -> never echoes raw secret!
        secret_key = "sk-cn-neverleakthiskey998877"
        res_save = _parse_resp(await app.handle_tool_call("app_save_api_key", {"api_key": secret_key}))
        assert res_save["ok"] is True
        assert secret_key not in json.dumps(res_save)
        assert res_save["snapshot"]["auth"]["station"] == "cn"
        assert res_save["snapshot"]["quota"]["available_balance"] == 186.4

        # 2. Check status
        st = _parse_resp(await app.handle_tool_call("avt_status", {}))
        assert st["ok"] is True
        assert st["ffmpeg"]["available"] is True
        assert secret_key not in json.dumps(st)

        # 3. Create mixed project
        created = _parse_resp(
            await app.handle_tool_call(
                "avt_create_project",
                {
                    "title": "鸡兔同笼速懂课",
                    "track": "education",
                    "aspect_ratio": "16:9",
                    "resolution": "1080p",
                    "chapters": [
                        {
                            "chapter_id": "ch01",
                            "title": "第1章：抬脚魔法",
                            "shots": [
                                {
                                    "shot_id": "s01",
                                    "title": "吹哨动画",
                                    "kind": "ai_video",
                                    "duration": 5,
                                    "draft": True,
                                    "action_prompt": "猫头鹰博士吹口哨",
                                    "dialogue": "全部动物抬起两只脚！",
                                },
                                {
                                    "shot_id": "s02",
                                    "title": "公式推导",
                                    "kind": "motion_card",
                                    "duration": 1.2,
                                    "motion_template": "formula_steps",
                                    "dialogue": "94减70等于24，兔子有12只。",
                                    "motion_payload": {"title": "鸡兔同笼公式", "steps": ["35 × 2 = 70", "94 - 70 = 24"]},
                                },
                            ],
                        }
                    ],
                },
            )
        )
        assert created["ok"] is True
        pid = created["project_id"]

        # 4. Run shots (draft AI + pure-code motion card)
        # Speed up polling in test by running through app's project manager or direct handler
        orig_poll = app.client.poll_video_generation

        async def fast_poll(task_id: str, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["poll_interval"] = 0.01
            return await orig_poll(task_id, **kwargs)

        app.client.poll_video_generation = fast_poll  # type: ignore[method-assign]

        run_out = _parse_resp(await app.handle_tool_call("avt_run_shots", {"project_id": pid}))
        assert run_out["ok"] is True
        assert run_out["run"]["executed"] == 2

        # 5. Upgrade draft s01 -> 1080p
        up_out = _parse_resp(await app.handle_tool_call("avt_upgrade_draft", {"project_id": pid, "shot_id": "s01"}))
        assert up_out["ok"] is True
        assert up_out["upgrade"]["take"]["resolution"] == "1080p"

        # 6. Compose final video deliverables via FFmpeg
        comp = _parse_resp(await app.handle_tool_call("avt_compose_video", {"project_id": pid, "fps": 30}))
        assert comp["ok"] is True
        assert Path(comp["deliverables"]["subtitled_mp4"]).exists()
        assert Path(comp["deliverables"]["clean_mp4"]).exists()
        assert Path(comp["deliverables"]["srt_path"]).exists()
        assert comp["deliverables"]["subtitled_mp4_url"].startswith(app.media_daemon.base_url)

        # 7. Generate Colab voice script
        voice = _parse_resp(await app.handle_tool_call("avt_colab_voice_script", {"project_id": pid}))
        assert voice["ok"] is True
        assert voice["colab_voice"]["line_count"] == 2
    finally:
        app.close()
