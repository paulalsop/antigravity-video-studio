"""Antigravity Video Studio (avt) — Commercial MCP Server & MCP App host."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import mcp.server.stdio
import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions
import PIL

from aitoken_client import AiTokenClient, AiTokenError, compute_file_sha256, crop_image_for_aspect
from auth_store import AuthStore, BrowserAuthManager, detect_station_from_key
from budget_guard import BudgetGuardManager, summarize_cost_ledger
from colab_voice_bridge import bind_voice_results_to_project, build_colab_voice_bundle
from composer import (
    PLATFORM_PRESETS,
    compose_animatic_preview,
    compose_project_video,
    extract_video_frame,
)
from errors import AVTError, atomic_copy_file, classify_exception, cleanup_stale_tmp_files
from media_daemon import MediaDaemon
from motion_renderer import (
    SUPPORTED_TEMPLATES,
    detect_cjk_font_info,
    render_motion_card,
    resolve_ffmpeg_bin,
)
from project_engine import (
    ProjectManager,
    append_ledger_entry,
    compile_shot_prompt,
    validate_storyboard,
)
from redaction import install_log_redaction, redact_obj, redact_text

UI_RESOURCE_URI = "ui://avt/app.html"
SERVER_VERSION = "0.3.0"

logger = install_log_redaction("avt")

# Three-track ready-to-use commercial starter templates for the Studio Template Gallery.
STARTER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "edu_chicken_rabbit",
        "track": "education",
        "badge": "教育精品课",
        "title": "60秒趣味讲题：鸡兔同笼抬脚魔法",
        "subtitle": "AI情景动画 + 纯代码分步竖式板书（16:9 横屏）",
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "budget_limit": 20.0,
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "第 1 章：情境引入与抬脚魔法",
                "shots": [
                    {
                        "shot_id": "s01",
                        "title": "农场清晨点名悬念",
                        "kind": "ai_video",
                        "duration": 10,
                        "model": "seedance-2.5",
                        "mode": "reference",
                        "resolution": "720p",
                        "draft": True,
                        "action_prompt": "阳光明媚的卡通农场草地上，猫头鹰数学博士拿着木质点名板清点小鸡和小兔，小动物们好奇探头，营造轻松有趣的问题悬念。",
                        "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"],
                        "camera": "中景缓推",
                        "lighting": "温暖晨光柔和投影",
                        "dialogue": "农场里一共有 35 个头、94 只脚，到底有几只小鸡、几只小兔呢？",
                        "sfx_prompt": "清脆鸟鸣与轻快木琴背景音",
                    },
                    {
                        "shot_id": "s02",
                        "title": "吹哨抬脚魔法演绎",
                        "kind": "ai_video",
                        "duration": 12,
                        "model": "seedance-2.5",
                        "mode": "reference",
                        "resolution": "480p",
                        "draft": True,
                        "action_prompt": "猫头鹰博士吹响金色口哨，草地上的小鸡齐刷刷抬起两只脚一屁股坐到草地上；白兔抬起两只前爪，稳稳用后腿站立并欢快招手。",
                        "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"],
                        "camera": "中景平视缓推",
                        "lighting": "通透日光立体质感",
                        "dialogue": "假如吹一声口哨，让每只动物都抬起 2 只脚——站着的就全是小兔子啦！",
                        "sfx_prompt": "清脆口哨声配合欢快草地轻音乐",
                    },
                    {
                        "shot_id": "s03",
                        "title": "分步竖式公式板书",
                        "kind": "motion_card",
                        "duration": 10,
                        "motion_template": "formula_steps",
                        "dialogue": "总共抬起 35 乘 2 等于 70 只脚，地上还剩 24 只脚，每只兔子留 2 只脚，所以兔子有 12 只！",
                        "motion_payload": {
                            "badge": "抬脚法 · 分步公式推导",
                            "title": "鸡兔同笼：35 个头，94 只脚",
                            "steps": [
                                {"expr": "① 全部抬起 2 只脚：35 × 2 = 70 (只)", "note": "小鸡 0 只脚着地，每只兔子还剩 2 只脚"},
                                {"expr": "② 地上剩下的脚：94 - 70 = 24 (只)", "note": "剩下的脚全都是小兔子的后腿！"},
                                {"expr": "③ 兔子数量：24 ÷ (4 - 2) = 12 (只)", "note": "小鸡数量 = 35 - 12 = 23 (只)"},
                            ],
                            "takeaway": "吹哨齐抬两只脚，剩脚除以二得兔！",
                        },
                    },
                    {
                        "shot_id": "s04",
                        "title": "随堂互动与口诀收尾",
                        "kind": "motion_card",
                        "duration": 8,
                        "motion_template": "quiz_recap",
                        "dialogue": "考考你：如果变成 20 个头、54 只脚，小兔子有几只？记住口诀秒出答案！",
                        "motion_payload": {
                            "question": "举一反三：20 个头、54 只脚，兔子有几只？",
                            "answer": "(54 - 20×2) ÷ 2 = 7 只小兔，13 只小鸡！",
                            "recap": "总脚减假设，差额除腿差，3 秒解鸡兔同笼！",
                        },
                    },
                ],
            }
        ],
    },
    {
        "id": "ecom_thermos_ad",
        "track": "ecommerce",
        "badge": "商品带货广告",
        "title": "15秒痛点带货：纯钛轻量保温杯",
        "subtitle": "9:16 竖屏抖音安全区 · 480p样片先验 + 参数/价格卡",
        "aspect_ratio": "9:16",
        "resolution": "1080p",
        "budget_limit": 15.0,
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "第 1 章：15秒黄金带货结构",
                "shots": [
                    {
                        "shot_id": "s01",
                        "title": "前3秒痛点强钩子",
                        "kind": "ai_video",
                        "duration": 5,
                        "model": "seedance-2.5",
                        "mode": "first_frame",
                        "resolution": "480p",
                        "draft": True,
                        "action_prompt": "通勤地铁场景中，白领皱眉拎起沉重发锈的普通不锈钢杯，随后画面顺滑切换为单手轻盈托起银色磨砂纯钛保温杯，水滴沿杯壁滑落。",
                        "style_tags": ["商业广告质感", "高清微距流光"],
                        "camera": "近景快速切镜",
                        "lighting": "高级冷暖撞色棚拍光",
                        "dialogue": "每天背个半斤重的不锈钢杯，泡咖啡还有铁锈味？试试这支羽量纯钛杯！",
                        "sfx_prompt": "清脆金属弹指声与动感节拍鼓点",
                    },
                    {
                        "shot_id": "s02",
                        "title": "核心卖点胶囊拆解",
                        "kind": "motion_card",
                        "duration": 5,
                        "motion_template": "spec_callout",
                        "dialogue": "99.9%纯钛抑菌内胆，泡茶泡咖啡零串味，整杯仅重 185 克！",
                        "motion_payload": {
                            "brand": "TI-LITE 旗舰纯钛系列",
                            "title": "为什么大家都换纯钛杯？",
                            "specs": ["99.9% 医用级纯钛抑菌内胆", "仅重 185g 比手机更轻盈", "24小时长效锁温保冰", "咖啡/牛奶/中药全能不串味"],
                        },
                    },
                    {
                        "shot_id": "s03",
                        "title": "限时到手价 CTA 收尾",
                        "kind": "motion_card",
                        "duration": 5,
                        "motion_template": "price_cta",
                        "dialogue": "今天直播间立减 120，到手只要 179，还送原装杯刷与运费险！",
                        "motion_payload": {
                            "headline": "旗舰源头直降 · 限时福利",
                            "original_price": "¥299",
                            "deal_price": "¥179",
                            "perks": ["顺丰包邮", "30天免费试用", "赠定制硅胶底垫"],
                            "cta_text": "点击下方小黄车 · 锁定纯钛体验 →",
                        },
                    },
                ],
            }
        ],
    },
    {
        "id": "cg_boss_awakening",
        "track": "game_cg",
        "badge": "游戏 CG 过场",
        "title": "宽银幕 Boss 登场：深渊领主苏醒",
        "subtitle": "21:9 电影画幅 · 尾帧无缝续接 + 烫金章节黑幕",
        "aspect_ratio": "21:9",
        "resolution": "1080p",
        "budget_limit": 30.0,
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "Act I：苍穹坠落之夜",
                "shots": [
                    {
                        "shot_id": "s01",
                        "title": "电影章节黑幕字卡",
                        "kind": "motion_card",
                        "duration": 4,
                        "motion_template": "cinematic_title",
                        "dialogue": "千年封印崩裂之夜，深渊王座再次苏醒。",
                        "motion_payload": {
                            "chapter_label": "ACT I  ·  THE ECLIPSE",
                            "title": "苍穹坠落之夜",
                            "subtitle": "深渊领主 · 阿尔托斯 登场",
                            "dialogue": "“凡人，你们惊扰了沉睡千年的灰烬。”",
                        },
                    },
                    {
                        "shot_id": "s02",
                        "title": "蓄力：黑曜石王座裂缝燃火",
                        "kind": "ai_video",
                        "duration": 6,
                        "model": "seedance-2.5",
                        "mode": "text_to_video",
                        "resolution": "480p",
                        "draft": True,
                        "action_prompt": "暴风雪中的破碎哥特圣殿中央，身披黑曜石重甲的巨型深渊领主缓缓抬头，面甲缝隙燃起灼热熔岩金光，地面石砖在威压下寸寸龟裂并悬浮起火星。",
                        "style_tags": ["UE5 暗黑写实", "电影宽银幕史诗"],
                        "camera": "低机位仰拍缓慢推进",
                        "lighting": "冰冷月光与熔岩逆光强对比",
                        "dialogue": "凡人，你们惊扰了沉睡千年的灰烬。",
                        "sfx_prompt": "沉重管风琴低鸣、金属甲胄摩擦与低频震动",
                    },
                    {
                        "shot_id": "s03",
                        "title": "爆发：尾帧续接巨剑斩裂苍穹",
                        "kind": "ai_video",
                        "duration": 6,
                        "model": "seedance-2.5",
                        "mode": "first_frame",
                        "resolution": "480p",
                        "draft": True,
                        "chain_from_previous_last_frame": True,
                        "action_prompt": "承接上一帧姿态，深渊领主轰然拔出燃烧着炽白烈焰的巨型符文大剑，猛力劈向大地，冲击波将四周积雪与尘雾环形震散，镜头轻微震颤。",
                        "style_tags": ["UE5 暗黑写实", "高燃粒子爆发"],
                        "camera": "环绕半圆加速拉远",
                        "lighting": "烈焰爆闪高动态光影",
                        "dialogue": "",
                        "sfx_prompt": "巨剑出鞘轰鸣、烈焰爆燃与交响铜管高潮",
                    },
                ],
            }
        ],
    },
    {
        "id": "edu_course_45m",
        "track": "education",
        "badge": "多章节长课",
        "title": "多章节精品网课：牛顿三大定律全解析",
        "subtitle": "首章试拍护栏 + 章节增量秒拼 + MP4 章节书签",
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "budget_limit": 80.0,
        "chapters": [
            {
                "chapter_id": "ch01",
                "title": "第 1 章：惯性定律与太空飞船实验",
                "shots": [
                    {
                        "shot_id": "c1_s01",
                        "title": "太空无摩擦滑行动画",
                        "kind": "ai_video",
                        "duration": 8,
                        "model": "seedance-2.5",
                        "mode": "text_to_video",
                        "resolution": "480p",
                        "draft": True,
                        "action_prompt": "深邃星空中，一艘可爱的科普小飞船关闭推进器后依然沿着直线匀速平稳滑行，宇航员老师挥手示意没有外力也能一直前进。",
                        "style_tags": ["科普 3D 扁平动画", "清晰高对比"],
                        "camera": "横移跟随镜头",
                        "lighting": "科幻星空柔光",
                        "dialogue": "关闭发动机后飞船为什么不会停下来？这就是牛顿第一定律——惯性！",
                        "sfx_prompt": "轻柔科幻电子铺底音乐",
                    },
                    {
                        "shot_id": "c1_s02",
                        "title": "牛顿第一定律核心图谱",
                        "kind": "motion_card",
                        "duration": 8,
                        "motion_template": "concept_diagram",
                        "dialogue": "一切物体在不受外力时，总保持静止或匀速直线运动状态。",
                        "motion_payload": {
                            "title": "牛顿第一定律（惯性定律）",
                            "subtitle": "力不是维持运动的原因，而是改变运动状态的原因",
                            "nodes": [
                                {"title": "不受外力", "detail": "合外力 F = 0，速度大小与方向均不改变"},
                                {"title": "惯性本质", "detail": "只与质量 m 有关，质量越大惯性越大"},
                                {"title": "生活实例", "detail": "急刹车身体前倾、拍打衣服抖落灰尘"},
                            ],
                        },
                    },
                ],
            },
            {
                "chapter_id": "ch02",
                "title": "第 2 章：F = ma 定量推导与例题",
                "shots": [
                    {
                        "shot_id": "c2_s01",
                        "title": "F=ma 分步推导板书",
                        "kind": "motion_card",
                        "duration": 10,
                        "motion_template": "formula_steps",
                        "dialogue": "推力越大加速度越大，质量越大加速度越小，合起来就是最经典的 F 等于 ma！",
                        "motion_payload": {
                            "badge": "牛顿第二定律 · 力学核心",
                            "title": "加速度与力、质量的定量关系",
                            "steps": [
                                {"expr": "① 质量不变时：a ∝ F（推力翻倍，加速翻倍）", "note": "控制变量法实验结论一"},
                                {"expr": "② 推力不变时：a ∝ 1 / m（车越重越难推）", "note": "控制变量法实验结论二"},
                                {"expr": "③ 国际单位统一：F = m · a（1 N = 1 kg·m/s²）", "note": "矢量同向、瞬时对应、独立作用"},
                            ],
                            "takeaway": "力是加速度之因，F = ma 瞬时同向！",
                        },
                    }
                ],
            },
        ],
    },
]

# Reusable JSON Schema fragments ensuring zero-ambiguity AI Agent tool calling.
_SHOT_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["shot_id", "title", "kind"],
    "properties": {
        "shot_id": {"type": "string", "description": "Unique shot identifier within project (e.g. 's01', 'c1_s02')."},
        "title": {"type": "string", "description": "Short human-readable shot title."},
        "kind": {
            "type": "string",
            "enum": ["ai_video", "motion_card"],
            "description": "'ai_video' uses aitoken video models; 'motion_card' renders $0.00 pure-code 60fps graphics.",
        },
        "duration": {"type": "number", "minimum": 1, "maximum": 30, "default": 5, "description": "Shot duration in seconds (AI recommended: 4-12s)."},
        "model": {"type": "string", "default": "seedance-2.5", "description": "Video model ID (seedance-2.5, seedance-2.0, seedance-flash, wan-3.0)."},
        "mode": {
            "type": "string",
            "enum": ["text_to_video", "first_frame", "first_last_frame", "reference"],
            "default": "text_to_video",
        },
        "resolution": {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "720p"},
        "draft": {"type": "boolean", "default": True, "description": "True = 480p low-cost preview; upgrade winners to 1080p via avt_upgrade_draft."},
        "chain_from_previous_last_frame": {"type": "boolean", "default": False, "description": "Feed previous shot's tail frame as this shot's first_frame."},
        "anchor_ids": {"type": "array", "items": {"type": "string"}, "description": "List of anchor_ids registered via avt_prepare_anchor."},
        "voice_anchor_id": {"type": "string", "description": "Optional audio anchor_id (requires at least one visual anchor!)."},
        "action_prompt": {"type": "string", "description": "Concrete start-to-end physical motion description."},
        "style_tags": {"type": "array", "items": {"type": "string"}, "description": "Visual style capsules (e.g. ['皮克斯 3D 卡通', '商业微距流光'])."},
        "camera": {"type": "string", "description": "Simple purposeful camera direction (e.g. '中景缓推')."},
        "lighting": {"type": "string", "description": "Lighting atmosphere (e.g. '温暖晨光柔和投影')."},
        "dialogue": {"type": "string", "description": "Exact spoken line synced across AI audio, Colab voice clone & ASS/SRT/VTT subtitles."},
        "sfx_prompt": {"type": "string", "description": "Ambient SFX and score cue."},
        "no_embedded_text": {"type": "boolean", "default": True, "description": "Keep true to prevent garbled native AI text/watermarks."},
        "motion_template": {"type": "string", "enum": list(SUPPORTED_TEMPLATES), "description": "Required when kind='motion_card'."},
        "motion_payload": {"type": "object", "description": "Template data object (e.g. title/steps/takeaway for formula_steps; specs for spec_callout; original_price/deal_price for price_cta)."},
    },
}

_CHAPTER_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["chapter_id", "title", "shots"],
    "properties": {
        "chapter_id": {"type": "string", "description": "Unique chapter ID (e.g. 'ch01')."},
        "title": {"type": "string", "description": "Chapter title (also written as MP4 chapter bookmark)."},
        "shots": {"type": "array", "items": _SHOT_ITEM_SCHEMA, "minItems": 1},
    },
}


def _make_tool(
    name: str,
    description: str,
    input_schema: dict[str, Any],
    *,
    meta: dict[str, Any] | None = None,
) -> types.Tool:
    payload: dict[str, Any] = {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
    }
    if meta is not None:
        payload["_meta"] = meta
    return types.Tool.model_validate(payload)


def _json_result(data: Any) -> list[types.TextContent]:
    safe = redact_obj(data)
    return [types.TextContent(type="text", text=json.dumps(safe, indent=2, ensure_ascii=False))]


def _recommend_next_step_from_validation(validation: dict[str, Any], project_id: str, *, animatic_ready: bool = False) -> str:
    """Return a concise, actionable next tool suggestion for the AI agent."""
    blockers = validation.get("blocking_errors") or []
    if blockers:
        first = blockers[0]
        return (
            f"Fix blocking error '{first.get('code')}' on {first.get('shot_id') or 'project'} "
            f"via avt_update_shot or avt_prepare_anchor before running paid shots."
        )
    est = validation.get("cost_estimate") or {}
    if not animatic_ready:
        return (
            f"Run avt_preview_animatic(project_id='{project_id}') for $0 pacing review or open_video_studio(project_id='{project_id}'), "
            f"then run avt_run_shots(project_id='{project_id}', draft=True"
            + (", pilot_only=True" if est.get("recommend_pilot_first") else "")
            + ")."
        )
    return (
        f"Open open_video_studio(project_id='{project_id}') to review the $0 Animatic, then run "
        f"avt_run_shots(project_id='{project_id}', draft=True"
        + (", pilot_only=True" if est.get("recommend_pilot_first") else "")
        + ")."
    )


def _summarize_project_compact(project: dict[str, Any]) -> dict[str, Any]:
    """Token-friendly project summary for LLM context (avoids dumping 100KB take histories)."""
    chapters_brief = []
    total_shots = 0
    done_shots = 0
    for ch in project.get("chapters") or []:
        ch_shots = ch.get("shots") or []
        total_shots += len(ch_shots)
        done_shots += sum(1 for s in ch_shots if s.get("status") == "succeeded")
        chapters_brief.append(
            {
                "chapter_id": ch["chapter_id"],
                "title": ch["title"],
                "shots": [
                    {
                        "shot_id": s["shot_id"],
                        "index": s.get("index"),
                        "title": s.get("title"),
                        "kind": s.get("kind"),
                        "duration": s.get("duration"),
                        "status": s.get("status"),
                        "takes_count": len(s.get("takes") or []),
                        "active_take": (
                            s["takes"][s["active_take_index"]].get("take_number")
                            if s.get("takes") and 0 <= int(s.get("active_take_index", -1)) < len(s["takes"])
                            else None
                        ),
                    }
                    for s in ch_shots
                ],
            }
        )
    return {
        "project_id": project["project_id"],
        "title": project["title"],
        "track": project.get("track"),
        "aspect_ratio": project.get("aspect_ratio"),
        "resolution": project.get("resolution"),
        "budget_limit": project.get("budget_limit"),
        "charged_amount": project.get("charged_amount", 0.0),
        "reserved_amount": project.get("reserved_amount", 0.0),
        "pilot_approved": bool(project.get("pilot_approved", False)),
        "anchors_count": len(project.get("anchors") or []),
        "total_shots": total_shots,
        "succeeded_shots": done_shots,
        "chapters": chapters_brief,
    }


class AVTStudioApp:
    """Stateful application container wiring AuthStore, AiTokenClient, BudgetGuard, ProjectManager & MediaDaemon."""

    def __init__(
        self,
        *,
        data_dir: Path,
        ui_html_path: Path | None = None,
        projects_root: Path | None = None,
        client: AiTokenClient | None = None,
        start_media_daemon: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.ui_html_path = (
            Path(ui_html_path)
            if ui_html_path
            else (Path(__file__).resolve().parent.parent / "ui" / "dist" / "app.html")
        )

        self.auth_store = AuthStore(self.data_dir)
        self.browser_auth = BrowserAuthManager(self.auth_store)
        self.client = client or AiTokenClient(self.auth_store, cache_dir=self.data_dir)
        self.budget_guard = BudgetGuardManager(self.data_dir)
        self.projects = ProjectManager(self.data_dir, default_projects_root=projects_root)
        self.media_daemon = MediaDaemon(self.data_dir, allowed_roots=[self.projects.default_projects_root])
        if start_media_daemon:
            self.media_daemon.start()

    def close(self) -> None:
        self.browser_auth.close_all()
        self.media_daemon.stop()

    def check_ffmpeg_status(self) -> dict[str, Any]:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        version = None
        filters: dict[str, bool] = {}
        try:
            ffmpeg = resolve_ffmpeg_bin("ffmpeg")
            ffprobe = resolve_ffmpeg_bin("ffprobe")
            available = True
            vproc = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=3)
            if vproc.returncode == 0 and vproc.stdout:
                version = vproc.stdout.splitlines()[0].strip()
            fproc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=4)
            if fproc.returncode == 0:
                fout = fproc.stdout
                for fname in ("loudnorm", "sidechaincompress", "ass", "overlay"):
                    filters[fname] = f" {fname} " in fout
        except Exception:
            available = False
        return {
            "available": available,
            "ffmpeg_path": ffmpeg,
            "ffprobe_path": ffprobe,
            "version": version,
            "filters": filters,
        }

    async def run_doctor(
        self,
        *,
        test_connectivity: bool = True,
        auto_cleanup_tmp: bool = False,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Comprehensive 1-click environment, FFmpeg, font, disk, daemon, aitoken & colab-gpu health check."""
        checks: list[dict[str, Any]] = []

        # 1. Python & Pillow
        checks.append(
            {
                "id": "runtime",
                "name": "Python & Pillow 渲染引擎",
                "status": "pass",
                "detail": f"Python {platform.python_version()} · Pillow {PIL.__version__} ({platform.system()} {platform.machine()})",
                "fix_hint": "",
            }
        )

        # 2. FFmpeg / ffprobe & filters
        ff = self.check_ffmpeg_status()
        if ff["available"]:
            missing_filters = [k for k, v in (ff.get("filters") or {}).items() if not v]
            # Note: missing 'ass' is non-fatal since AVT falls back to Pillow PNG overlay automatically
            only_ass_missing = missing_filters == ["ass"]
            checks.append(
                {
                    "id": "ffmpeg",
                    "name": "FFmpeg / FFprobe 母带管线",
                    "status": "pass" if not missing_filters or only_ass_missing else "warn",
                    "detail": f"{ff.get('version') or ff['ffmpeg_path']}"
                    + (" (无 libass，自动启用 Pillow PNG 字幕渲染回退)" if only_ass_missing else ""),
                    "fix_hint": "" if not missing_filters else f"缺失滤镜: {', '.join(missing_filters)}，可重装完整版 ffmpeg。",
                }
            )
        else:
            checks.append(
                {
                    "id": "ffmpeg",
                    "name": "FFmpeg / FFprobe 母带管线",
                    "status": "fail",
                    "detail": "未检测到 ffmpeg 或 ffprobe 可执行文件。",
                    "fix_hint": "请先安装 FFmpeg：macOS 执行 `brew install ffmpeg`，Ubuntu/Debian 执行 `sudo apt install ffmpeg`。",
                }
            )

        # 3. CJK Font Probe
        font_info = detect_cjk_font_info()
        checks.append(
            {
                "id": "cjk_font",
                "name": "中文字体探测（板书 & 字幕）",
                "status": "pass" if font_info["cjk_ready"] else "warn",
                "detail": f"{font_info['family']} ({font_info['path'] or '内置回退字体'})",
                "fix_hint": "" if font_info["cjk_ready"] else "建议安装 Noto Sans CJK 或通过环境变量 AVT_CJK_FONT 指定中文字体路径。",
            }
        )

        # 4. Disk Space
        check_dir = self.projects.default_projects_root
        check_dir.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(check_dir)
        free_gb = round(usage.free / (1024**3), 2)
        disk_status = "pass" if free_gb >= 2.0 else ("warn" if free_gb >= 0.3 else "fail")
        checks.append(
            {
                "id": "disk_space",
                "name": "本地工程磁盘剩余空间",
                "status": disk_status,
                "detail": f"{free_gb:.2f} GB 可用 ({check_dir})",
                "fix_hint": "" if disk_status == "pass" else "高清视频与多章节工程建议保留至少 2 GB 可用磁盘空间。",
            }
        )

        # 5. Local Media Daemon
        daemon_ok = self.media_daemon.port > 0
        checks.append(
            {
                "id": "media_daemon",
                "name": "127.0.0.1 流媒体与直传守护",
                "status": "pass" if daemon_ok else "warn",
                "detail": f"{self.media_daemon.origin} (HTTP 206 Range + 随机会话令牌)" if daemon_ok else "未启动（Headless 模式）",
                "fix_hint": "" if daemon_ok else "重启 avt MCP 服务以启用本地流媒体预览与拖拽上传。",
            }
        )

        # 6. AiToken Dual-Station Auth, Routing & Live Connectivity
        auth_st = self.auth_store.get_public_status()
        if not auth_st["authenticated"]:
            checks.append(
                {
                    "id": "aitoken_auth",
                    "name": "aitoken 双站密钥与连通性",
                    "status": "warn",
                    "detail": f"当前站点 {auth_st['station_short']} 未配置 API Key（仍可免费使用纯代码动效卡与 $0 Animatic 预演）",
                    "fix_hint": "调用 avt_login 或在工作台右上角配置 sk-cn-...（国内站）或 sk-...（国际站）API Key。",
                }
            )
        else:
            raw_key = self.auth_store.get_api_key() or ""
            detected_st = detect_station_from_key(raw_key)
            route_note = ""
            if detected_st != auth_st["station"]:
                route_note = f" [警告：密钥前缀归属 {detected_st}，当前激活站点为 {auth_st['station']}]"
            if test_connectivity:
                try:
                    ping = await self.client.test_connectivity()
                    checks.append(
                        {
                            "id": "aitoken_auth",
                            "name": "aitoken 双站密钥与连通性",
                            "status": "warn" if route_note else "pass",
                            "detail": (
                                f"{auth_st['station_short']} ({auth_st['key_masked']}) · 延迟 {ping['latency_ms']}ms · "
                                f"余额 {auth_st['currency_symbol']}{ping['available_balance']:.2f} · 模型 {ping['models_count']} 个{route_note}"
                            ),
                            "fix_hint": "检查站点切换是否与 Key 前缀一致。" if route_note else "",
                        }
                    )
                except Exception as exc:
                    checks.append(
                        {
                            "id": "aitoken_auth",
                            "name": "aitoken 双站密钥与连通性",
                            "status": "fail",
                            "detail": f"{auth_st['station_short']} 连通性测试失败：{redact_text(str(exc))}",
                            "fix_hint": "检查网络连接、API Key 是否过期或站点是否匹配（sk-cn- 走国内站，sk- 走国际站）。",
                        }
                    )
            else:
                checks.append(
                    {
                        "id": "aitoken_auth",
                        "name": "aitoken 双站密钥与路由",
                        "status": "warn" if route_note else "pass",
                        "detail": f"{auth_st['station_short']} ({auth_st['key_masked']}) -> {auth_st['api_base']}{route_note}",
                        "fix_hint": "可传入 test_connectivity=true 进行真实余额与延迟探测。" if not route_note else "建议切换至与 Key 前缀匹配的站点。",
                    }
                )

        # 7. Optional /colab-gpu Plugin Detection
        colab_plugin_dir = Path.home() / ".gemini" / "config" / "plugins" / "colab-gpu"
        colab_installed = colab_plugin_dir.exists()
        checks.append(
            {
                "id": "colab_gpu",
                "name": "/colab-gpu 零样本语音克隆联动",
                "status": "pass",
                "detail": "已检测到 colab-gpu 插件（支持 CosyVoice 2 / IndexTTS-2 专属音色克隆）"
                if colab_installed
                else "未检测到 colab-gpu 插件（可选；默认 Seedance 原生有声即可零门槛出片）",
                "fix_hint": "" if colab_installed else "如需克隆本人/老师专属音色，可安装 colab-gpu 插件。",
            }
        )

        # 8. Stale temp files check / optional cleanup
        stale_targets = [self.data_dir]
        try:
            _, pdir = self.projects.load_project(project_id)
            stale_targets.append(pdir)
        except FileNotFoundError:
            pass
        if auto_cleanup_tmp:
            cleaned = sum(len(cleanup_stale_tmp_files(d)) for d in stale_targets)
            checks.append(
                {
                    "id": "temp_hygiene",
                    "name": "残留临时文件清理",
                    "status": "pass",
                    "detail": f"已自动清理 {cleaned} 个残留 .tmp 临时文件。",
                    "fix_hint": "",
                }
            )
        else:
            stale_count = sum(
                1
                for d in stale_targets
                if d.exists()
                for p in d.rglob("*")
                if (p.is_file() and (p.name.endswith(".tmp") or ".tmp." in p.name)) or (p.is_dir() and p.name == "_sub_pngs")
            )
            checks.append(
                {
                    "id": "temp_hygiene",
                    "name": "残留临时文件检查",
                    "status": "pass" if stale_count == 0 else "warn",
                    "detail": "无中断残留 .tmp 垃圾文件" if stale_count == 0 else f"发现 {stale_count} 个中断残留临时文件",
                    "fix_hint": "" if stale_count == 0 else "调用 avt_doctor(auto_cleanup_tmp=true) 一键安全清理。",
                }
            )

        passed = sum(1 for c in checks if c["status"] == "pass")
        warnings = sum(1 for c in checks if c["status"] == "warn")
        failed = sum(1 for c in checks if c["status"] == "fail")
        overall = "action_required" if failed > 0 else ("degraded" if warnings > 0 else "healthy")
        icons = {"pass": "✓", "warn": "⚠", "fail": "✕"}
        summary_lines = [f"{icons[c['status']]} {c['name']}: {c['detail']}" for c in checks]

        return redact_obj(
            {
                "ok": True,
                "overall_status": overall,
                "passed": passed,
                "warnings": warnings,
                "failed": failed,
                "summary_lines": summary_lines,
                "checks": checks,
            }
        )

    def _enrich_project_urls(self, project: dict[str, Any], project_dir: Path) -> dict[str, Any]:
        """Fast-clone project dict and attach token-gated media_daemon streaming URLs for UI playback."""
        self.media_daemon.register_root(project_dir)

        def _clone(obj: Any) -> Any:
            t = type(obj)
            if t is dict:
                return {k: _clone(v) for k, v in obj.items()}
            if t is list:
                return [_clone(v) for v in obj]
            return obj

        enriched = _clone(project)
        enriched["project_dir"] = str(project_dir)
        anchors_by_id = {a["anchor_id"]: a for a in enriched.get("anchors") or []}
        url_cache: dict[str, str | None] = {}

        def _url_if_exists(p_str: str | None) -> str | None:
            if not p_str:
                return None
            if p_str in url_cache:
                return url_cache[p_str]
            url = self.media_daemon.media_url_for(p_str) if os.path.exists(p_str) else None
            url_cache[p_str] = url
            return url

        for anc in enriched.get("anchors") or []:
            u = _url_if_exists(anc.get("local_path"))
            if u:
                anc["media_url"] = u

        for ch in enriched.get("chapters") or []:
            for sh in ch.get("shots") or []:
                sh["compiled_prompt"] = compile_shot_prompt(sh, anchors_by_id)
                for tk in sh.get("takes") or []:
                    u = _url_if_exists(tk.get("local_video_path"))
                    if u:
                        tk["media_url"] = u
                    lf_u = _url_if_exists(tk.get("local_last_frame_path"))
                    if lf_u:
                        tk["last_frame_media_url"] = lf_u

        deliv = enriched.get("deliverables") or {}
        for key in ("subtitled_mp4", "clean_mp4", "srt_path", "vtt_path", "ass_path", "cover_jpg", "animatic_mp4"):
            u = _url_if_exists(deliv.get(key))
            if u:
                deliv[f"{key}_url"] = u
        for ch_item in deliv.get("chapter_pack") or []:
            u = _url_if_exists(ch_item.get("path"))
            if u:
                ch_item["media_url"] = u
        return enriched

    async def get_studio_snapshot(self, project_id_or_dir: str | None = None, *, fetch_remote: bool = True) -> dict[str, Any]:
        auth_status = self.auth_store.get_public_status()
        quota: dict[str, Any] | None = None
        models: list[dict[str, Any]] = []
        remote_error: str | None = None

        if fetch_remote and auth_status["authenticated"]:
            try:
                quota = await self.client.get_quota()
            except Exception as exc:
                remote_error = redact_text(str(exc))
            try:
                models = await self.client.list_models()
            except Exception as exc:
                if not remote_error:
                    remote_error = redact_text(str(exc))

        active_project: dict[str, Any] | None = None
        cost_estimate: dict[str, Any] | None = None
        validation: dict[str, Any] | None = None
        cost_ledger_summary: dict[str, Any] | None = None
        try:
            proj, pdir = self.projects.load_project(project_id_or_dir)
            active_project = self._enrich_project_urls(proj, pdir)
            cost_estimate = self.budget_guard.estimate_project_cost(
                proj,
                currency=auth_status["currency"],
                models_catalog=models or None,
            )
            validation = validate_storyboard(
                proj,
                budget_guard=self.budget_guard,
                currency=auth_status["currency"],
                available_balance=quota["available_balance"] if quota else None,
                models_catalog=models or None,
            )
            cost_ledger_summary = summarize_cost_ledger(proj, currency=auth_status["currency"])
        except FileNotFoundError:
            pass

        ip_items = []
        for it in self.media_daemon.ip_library.list_items():
            row = dict(it)
            if row.get("local_path") and Path(row["local_path"]).exists():
                row["media_url"] = self.media_daemon.media_url_for(row["local_path"])
            ip_items.append(row)

        return redact_obj(
            {
                "auth": auth_status,
                "quota": quota,
                "remote_error": remote_error,
                "models": models,
                "guardrails": self.budget_guard.get_config().to_dict(),
                "ffmpeg": self.check_ffmpeg_status(),
                "media_daemon": {
                    "origin": self.media_daemon.origin,
                    "base_url": self.media_daemon.base_url,
                },
                "active_project": active_project,
                "cost_estimate": cost_estimate,
                "validation": validation,
                "cost_ledger": cost_ledger_summary,
                "platform_presets": list(PLATFORM_PRESETS.values()),
                "recent_projects": self.projects.list_projects(),
                "ip_library": ip_items,
                "starter_templates": STARTER_TEMPLATES,
            }
        )

    def get_ui_resource_meta(self) -> dict[str, Any]:
        origin = self.media_daemon.origin
        return {
            "ui": {
                "csp": {
                    "connectDomains": [origin],
                    "resourceDomains": [origin],
                }
            }
        }

    def read_ui_html(self) -> str:
        if self.ui_html_path.exists():
            return self.ui_html_path.read_text(encoding="utf-8")
        return (
            "<!doctype html><html><body style='background:#0b0d13;color:#f4f4f5;font-family:sans-serif;padding:24px'>"
            "<h2>Antigravity Video Studio UI Not Built</h2>"
            "<p>Run <code>cd ui &amp;&amp; npm install &amp;&amp; npm run build</code> to generate <code>ui/dist/app.html</code>.</p>"
            "</body></html>"
        )

    def build_tool_list(self) -> list[types.Tool]:
        pane_meta = {
            "ui": {
                "resourceUri": UI_RESOURCE_URI,
                "visibility": ["model", "app"],
                "surfaces": ["aux_pane", "global"],
            }
        }
        inline_meta = {
            "ui": {
                "resourceUri": UI_RESOURCE_URI,
                "visibility": ["model", "app"],
                "surfaces": ["inline"],
            }
        }
        app_only_meta = {
            "ui": {
                "resourceUri": UI_RESOURCE_URI,
                "visibility": ["app"],
            }
        }

        return [
            # --- Panel, Health & Account Tools (Model + UI) ---
            _make_tool(
                "open_video_studio",
                "Open the 3-column Antigravity Video Studio workbench (aux_pane & global) with NLE filmstrip timeline, live monitor, 5D inspector, and asset vault. When to use: at key human review milestones (anchor crop check, $0 Animatic review, Take selection/1080p upgrade, or final export). Tip: pass project_id to focus a specific project immediately.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string", "description": "Optional project_id, slug, or directory path to focus."},
                    },
                },
                meta=pane_meta,
            ),
            _make_tool(
                "avt_list_projects",
                "Discover and list recent video projects across ~/avt-projects and the studio index (slug, title, track, shot_count, total_cost, updated_at, project_dir). When to use: at the start of a new conversation when the user wants to resume, edit, or inspect a previous video without manually pasting a folder path.",
                {
                    "type": "object",
                    "properties": {
                        "track": {
                            "type": "string",
                            "enum": ["education", "ecommerce", "game_cg"],
                            "description": "Optional filter by creative vertical track.",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 50,
                            "default": 20,
                            "description": "Maximum number of recent projects to return (default 20).",
                        },
                    },
                },
            ),
            _make_tool(
                "avt_doctor",
                "Run a full-stack diagnostic check for FFmpeg/filters, CJK fonts, disk space, media_daemon, aitoken connectivity/balance, /colab-gpu availability, and orphaned .tmp files. When to use: on first setup or whenever FFmpeg, fonts, or API network errors occur. Tip: pass auto_cleanup_tmp=True to reclaim stale temp files.",
                {
                    "type": "object",
                    "properties": {
                        "test_connectivity": {"type": "boolean", "default": True, "description": "Ping active aitoken station to verify latency, balance & models."},
                        "auto_cleanup_tmp": {"type": "boolean", "default": False, "description": "Set true to automatically delete orphaned .tmp files."},
                        "project_id": {"type": "string", "description": "Optional project_id to include in temp hygiene check."},
                    },
                },
            ),
            _make_tool(
                "avt_status",
                "Inspect dual-station auth status (CN CNY / Global USD), live balance & frozen quota, budget guardrails, FFmpeg readiness, recent projects, and active project summary. When to use: as your fast first call before proposing a storyboard or budget estimate.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string", "description": "Optional project_id or slug; defaults to most recent project."},
                    },
                },
            ),
            _make_tool(
                "avt_login",
                "Open the secure login & API Key card (loopback browser auth or private 0600 key input) for cn.aitoken.tools / aitoken.tools. When to use: when avt_status reports authenticated=false and the user wants paid AI video shots. Guardrail: NEVER ask the user to paste raw API keys into chat.",
                {
                    "type": "object",
                    "properties": {
                        "station": {"type": "string", "enum": ["cn", "global"], "description": "Target station: 'cn' (CNY, sk-cn-*) or 'global' (USD, sk-*)."},
                        "start_browser_auth": {"type": "boolean", "default": True},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_guardrails",
                "View or update financial safety guardrails (account minimum balance floor, default single-project spend cap, Chapter-1 pilot gate). When to use: when the user wants to raise/lower budget limits or disable the pilot gate.",
                {
                    "type": "object",
                    "properties": {
                        "min_balance_floor": {"type": "number", "minimum": 0, "description": "Pause batch jobs if balance would drop below this amount in active station currency (0 disables)."},
                        "default_project_budget": {"type": "number", "minimum": 0.5, "description": "Default single-project spend cap in active station currency."},
                        "require_pilot_for_long_projects": {"type": "boolean", "description": "Require Chapter 1 pilot approval before batching multi-chapter projects."},
                        "pilot_shot_threshold": {"type": "integer", "minimum": 2, "description": "AI shot count threshold triggering the pilot gate (default 8)."},
                    },
                },
            ),
            # --- Full Production Pipeline Tools (Model Visible) ---
            _make_tool(
                "avt_create_project",
                "Create or update a structured video project (Project -> Chapter[] -> Shot[]) combining AI video shots and $0.00 pure-code 60fps motion cards, automatically validating the storyboard and forecasting cost. When to use: immediately after presenting/confirming the storyboard plan. Tip: pass auto_animatic=True to create, validate, and synthesize the $0 Animatic rough-cut in 1 single tool call.",
                {
                    "type": "object",
                    "required": ["title", "chapters"],
                    "properties": {
                        "title": {"type": "string", "description": "Project title (e.g. '60秒趣味讲题：鸡兔同笼')."},
                        "slug": {"type": "string", "description": "Optional URL-safe folder slug."},
                        "track": {"type": "string", "enum": ["education", "ecommerce", "game_cg"], "default": "education"},
                        "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "21:9", "1:1"], "default": "16:9"},
                        "resolution": {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "1080p"},
                        "budget_limit": {"type": "number", "minimum": 0.5, "description": "Hard spend ceiling for this project in active station currency."},
                        "auto_animatic": {
                            "type": "boolean",
                            "default": False,
                            "description": "Set true to immediately synthesize the $0.00 Animatic preview MP4 in the same call when validation passes.",
                        },
                        "animatic_resolution": {
                            "type": "string",
                            "enum": ["480p", "720p", "1080p"],
                            "default": "720p",
                            "description": "Resolution used when auto_animatic=True (default 720p).",
                        },
                        "chapters": {"type": "array", "items": _CHAPTER_ITEM_SCHEMA, "minItems": 1},
                        "anchors": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["anchor_id", "name"],
                                "properties": {
                                    "anchor_id": {"type": "string"},
                                    "name": {"type": "string"},
                                    "asset_type": {"type": "string", "enum": ["image", "audio", "video"], "default": "image"},
                                    "local_path": {"type": "string"},
                                    "asset_id": {"type": "string"},
                                },
                            },
                        },
                    },
                },
            ),
            _make_tool(
                "avt_validate_storyboard",
                "Run pre-flight validation BEFORE spending credits: checks shot durations, aspect alignment, reference_audio visual-input constraints, chaining order, and budget/pilot guardrails. When to use: after editing shots/anchors and before calling avt_run_shots.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string", "description": "Project ID or slug; defaults to active project."},
                    },
                },
            ),
            _make_tool(
                "avt_prepare_anchor",
                "Register a local product/character image, video, or voice clip (with SHA256 dedup upload) OR generate a fresh character/first-frame image via /v1/images/generations adapted to project aspect ratio. When to use: before AI video generation whenever visual or voice consistency matters. Guardrail: use crop_mode='blur_pad' for vertical product photos to avoid clipping packaging edges.",
                {
                    "type": "object",
                    "required": ["anchor_id", "name"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "anchor_id": {"type": "string", "description": "Short anchor key referenced by shot.anchor_ids (e.g. 'owl_teacher', 'product_cup')."},
                        "name": {"type": "string", "description": "Display name shown in UI and prompts."},
                        "asset_type": {"type": "string", "enum": ["image", "audio", "video"], "default": "image"},
                        "local_path": {"type": "string", "description": "Existing local file path to adapt & upload (mutually optional with generate_prompt)."},
                        "generate_prompt": {"type": "string", "description": "Prompt to generate a fresh anchor image via /v1/images/generations."},
                        "image_model": {"type": "string", "default": "seedream-5.5"},
                        "crop_mode": {"type": "string", "enum": ["crop", "blur_pad", "none"], "default": "crop", "description": "'crop' = center-crop; 'blur_pad' = frosted-glass padding preventing edge/head clipping."},
                        "upload_to_cloud": {"type": "boolean", "default": True},
                    },
                },
            ),
            _make_tool(
                "avt_update_shot",
                "Patch 5D prompt fields, synced dialogue/subtitles, model/draft flags on a single shot, switch active Take, or reorder a shot without resending full project JSON. When to use: when applying a user edit or [AVT 导演修改单] from the workbench.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string", "description": "Target shot_id to edit or switch takes on."},
                        "updates": {
                            "type": "object",
                            "description": "Allowed fields: title, duration, model, mode, resolution, draft, anchor_ids, voice_anchor_id, action_prompt, style_tags, camera, lighting, dialogue, sfx_prompt, no_embedded_text, custom_prompt_override, motion_template, motion_payload, chain_from_previous_last_frame.",
                        },
                        "select_take_number": {"type": "integer", "minimum": 1, "description": "Optional: switch active Take to this take_number."},
                        "move_direction": {"type": "string", "enum": ["up", "down"], "description": "Optional: move shot earlier ('up') or later ('down') in its chapter."},
                    },
                },
            ),
            _make_tool(
                "avt_render_motion_shot",
                "Render a $0.00 pure-code 60fps motion graphic clip (formula_steps, concept_diagram, quiz_recap, spec_callout, price_cta, cinematic_title, animatic_card) locally via Pillow + FFmpeg. When to use: for any math derivation, diagram, product spec list, price CTA, or title card so text is 100% crisp and free.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string", "description": "Existing shot_id inside the project to render and save as a Take."},
                        "template": {"type": "string", "enum": list(SUPPORTED_TEMPLATES)},
                        "payload": {"type": "object", "description": "Template-specific JSON payload (title, steps/nodes/specs/prices)."},
                        "duration": {"type": "number", "minimum": 1, "maximum": 30, "default": 4.0},
                        "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "21:9", "1:1"], "default": "16:9"},
                        "resolution": {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "1080p"},
                        "output_path": {"type": "string", "description": "Optional standalone output .mp4 path when not bound to a project shot."},
                    },
                },
            ),
            _make_tool(
                "avt_preview_animatic",
                "Synthesize a $0.00 full-film Animatic rough-cut MP4 in seconds (storyboard cards, Ken Burns anchors, real motion cards, subtitles & optional BGM). When to use: BEFORE paid video generation so the user can approve pacing, dialogue speed, and structure at zero cost.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "bgm_path": {"type": "string", "description": "Optional local BGM audio file path."},
                        "bgm_volume": {"type": "number", "minimum": 0.02, "maximum": 0.6, "default": 0.14},
                        "fps": {"type": "integer", "enum": [24, 30], "default": 24},
                        "resolution": {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "720p"},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_run_shots",
                "Execute AI video generation and/or pure-code motion cards with checkpoint resume, 480p draft mode, force_reroll (preserves all previous Takes), dry_run simulation, and budget/pilot guardrails. When to use: ONLY after user approves the budget/storyboard. Guardrail: default to draft=True (480p) first; use pilot_only=True on multi-chapter projects.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_ids": {"type": "array", "items": {"type": "string"}, "description": "Optional subset of shot_ids to run or reroll."},
                        "chapter_id": {"type": "string", "description": "Optional single chapter_id to run."},
                        "pilot_only": {"type": "boolean", "default": False, "description": "Run Chapter 1 only for multi-chapter pilot approval."},
                        "approve_pilot": {"type": "boolean", "default": False, "description": "Set true after user approves Chapter 1 pilot to unlock remaining chapters."},
                        "draft": {"type": "boolean", "description": "Override shot draft flag (true = low-cost 480p preview)."},
                        "force_reroll": {"type": "boolean", "default": False, "description": "Set true to generate a fresh Take even if the shot already succeeded (preserves all previous Takes!)."},
                        "dry_run": {"type": "boolean", "default": False, "description": "Set true to simulate execution & cost ledger with $0 API spend."},
                        "concurrency": {"type": "integer", "minimum": 1, "maximum": 6, "default": 3},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_cancel_run",
                "Cleanly cancel an in-flight batch generation run, releasing reserved budget, attempting upstream cancellation, and deleting partial .tmp files. When to use: when the user asks to abort or pause an ongoing batch.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                    },
                },
            ),
            _make_tool(
                "avt_upgrade_draft",
                "Losslessly upgrade an approved 480p Seedance 2.5 draft Take to 1080p using its original seed via draft_task_id. When to use: right after the user selects winning 480p draft Takes and approves final HD production.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "target_resolution": {"type": "string", "enum": ["720p", "1080p"], "default": "1080p"},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_extract_frame",
                "Extract an HD cover image (cover.jpg) at a specific timestamp, OR extract a shot's final frame and bind it as the next shot's first_frame for seamless continuity. When to use: to capture a high-CTR video thumbnail (action='cover') or chain CG/action beats seamlessly (action='chain_to_next').",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "action": {
                            "type": "string",
                            "enum": ["cover", "chain_to_next"],
                            "default": "cover",
                            "description": "'cover' exports HD cover.jpg; 'chain_to_next' extracts tail frame & binds it as next shot's first_frame.",
                        },
                        "timestamp": {"type": "number", "minimum": 0, "description": "Optional seek timestamp in seconds (for action='cover')."},
                    },
                },
            ),
            _make_tool(
                "avt_compose_video",
                "Master the final video locally via FFmpeg: normalize VFR/SAR/silent clips, apply BGM voice ducking & EBU R128 loudnorm, burn paginated CJK subtitles, write MP4 chapter bookmarks, extract cover.jpg, and export subtitled .mp4 + clean .mp4 + .srt + .vtt + chapter packs. When to use: once all shots have approved Takes. Tip: pass platform_preset ('douyin_9x16', 'bilibili_16x9', 'cinema_21x9', 'square_1x1') for 1-click platform delivery.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "platform_preset": {
                            "type": "string",
                            "enum": list(PLATFORM_PRESETS.keys()),
                            "description": "Optional one-click delivery preset: 'douyin_9x16', 'bilibili_16x9', 'cinema_21x9', 'square_1x1'.",
                        },
                        "fps": {"type": "integer", "enum": [24, 25, 30, 60], "default": 30},
                        "bgm_path": {"type": "string", "description": "Optional local background music file path."},
                        "bgm_volume": {"type": "number", "minimum": 0.02, "maximum": 0.6, "default": 0.14},
                        "enable_loudnorm": {"type": "boolean", "default": True},
                        "burn_subtitles": {"type": "boolean", "default": True},
                        "export_chapter_packs": {"type": "boolean", "default": True},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_cost_ledger",
                "Inspect the itemized Cost Ledger for a project (timestamps, models, shots, 480p draft vs 1080p HD vs $0 renders, and total spend vs budget cap). When to use: when summarizing final spend or auditing costs with the user.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                    },
                },
            ),
            _make_tool(
                "avt_colab_voice_script",
                "Generate a CosyVoice 2 / IndexTTS-2 zero-shot voice cloning batch script for /colab-gpu (saved to disk to conserve tokens) OR bind completed voice_result_manifest.json WAVs back onto project shots. When to use: ONLY when the user explicitly requests cloning a specific teacher/brand voice across shots.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "reference_audio_filename": {"type": "string", "default": "teacher_voice_8s.wav"},
                        "reference_transcript": {"type": "string", "default": ""},
                        "engine": {"type": "string", "enum": ["cosyvoice2", "indextts2"], "default": "cosyvoice2"},
                        "bind_manifest_path": {"type": "string", "description": "If provided, binds downloaded Colab voice WAV outputs back to project shots."},
                        "include_script_inline": {"type": "boolean", "default": False, "description": "Set true only if you need the full Python script string inline (default saves to disk to conserve tokens)."},
                    },
                },
            ),
            # --- Private UI Interaction Tools (APP_ONLY — hidden from LLM) ---
            _make_tool(
                "app_save_api_key",
                "UI-only: Save user API key privately (0600, atomic) with automatic CN/Global station routing.",
                {
                    "type": "object",
                    "required": ["api_key"],
                    "properties": {
                        "api_key": {"type": "string"},
                        "station": {"type": "string", "enum": ["cn", "global"]},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_switch_station",
                "UI-only: Switch active station between cn.aitoken.tools and aitoken.tools.",
                {
                    "type": "object",
                    "required": ["station"],
                    "properties": {"station": {"type": "string", "enum": ["cn", "global"]}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_start_browser_auth",
                "UI-only: Start temporary 127.0.0.1 loopback callback server for one-click web auth.",
                {
                    "type": "object",
                    "properties": {"station": {"type": "string", "enum": ["cn", "global"]}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_poll_browser_auth",
                "UI-only: Poll active loopback browser auth session.",
                {
                    "type": "object",
                    "required": ["session_id"],
                    "properties": {"session_id": {"type": "string"}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_logout",
                "UI-only: Clear saved credentials for active or specified station.",
                {
                    "type": "object",
                    "properties": {"station": {"type": "string", "enum": ["cn", "global", "all"]}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_refresh_studio",
                "UI-only: Fetch fresh studio snapshot (auth, quota, models, project, validation, ledger, media URLs, IP library).",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "fetch_remote": {"type": "boolean", "default": True},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_run_doctor",
                "UI-only: Run avt_doctor health diagnostics for the Studio Doctor modal.",
                {
                    "type": "object",
                    "properties": {
                        "test_connectivity": {"type": "boolean", "default": True},
                        "auto_cleanup_tmp": {"type": "boolean", "default": False},
                        "project_id": {"type": "string"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_test_connectivity",
                "UI-only: Ping active aitoken station to test key validity, latency and balance.",
                {
                    "type": "object",
                    "properties": {"station": {"type": "string", "enum": ["cn", "global"]}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_reroll_shot",
                "UI-only: Reroll a single shot preserving all previous takes in history.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "updates": {"type": "object"},
                        "draft": {"type": "boolean"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_upgrade_draft_shot",
                "UI-only: Upgrade a 480p draft shot take to 1080p.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "target_resolution": {"type": "string", "default": "1080p"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_compose_project",
                "UI-only: Compose and export all commercial deliverable packages with optional platform preset.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "platform_preset": {"type": "string"},
                        "burn_subtitles": {"type": "boolean", "default": True},
                        "export_chapter_packs": {"type": "boolean", "default": True},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_preview_animatic",
                "UI-only: Synthesize $0.00 Animatic rough-cut preview MP4 for the active project.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "resolution": {"type": "string", "default": "720p"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_cancel_run",
                "UI-only: Cancel any in-flight batch generation on the active project.",
                {
                    "type": "object",
                    "properties": {"project_id": {"type": "string"}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_update_guardrails",
                "UI-only: Persist updated balance floor, project budget cap, or pilot gate.",
                {
                    "type": "object",
                    "properties": {
                        "min_balance_floor": {"type": "number"},
                        "default_project_budget": {"type": "number"},
                        "require_pilot_for_long_projects": {"type": "boolean"},
                        "pilot_shot_threshold": {"type": "integer"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_update_shot",
                "UI-only: Save 5D structured prompt, style pills, or synced dialogue/subtitle edits on a shot.",
                {
                    "type": "object",
                    "required": ["shot_id", "updates"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "updates": {"type": "object"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_select_take",
                "UI-only: Switch the active Take of a shot without deleting any historical takes.",
                {
                    "type": "object",
                    "required": ["shot_id", "take_number"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "take_number": {"type": "integer"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_toggle_take_star",
                "UI-only: Toggle star-lock on a Take in a shot's version history.",
                {
                    "type": "object",
                    "required": ["shot_id", "take_number"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "take_number": {"type": "integer"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_reorder_shots",
                "UI-only: Drag-reorder or move a shot up/down within its chapter.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "chapter_id": {"type": "string"},
                        "ordered_shot_ids": {"type": "array", "items": {"type": "string"}},
                        "move_shot_id": {"type": "string"},
                        "direction": {"type": "string", "enum": ["up", "down"]},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_chain_last_frame",
                "UI-only: Extract tail frame of a shot and chain it as first_frame anchor for the next shot.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_extract_cover",
                "UI-only: Extract an HD cover.jpg frame from a shot at the specified timestamp.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "timestamp": {"type": "number"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_validate_storyboard",
                "UI-only: Run pre-flight storyboard validation for the UI banner/modal.",
                {
                    "type": "object",
                    "properties": {"project_id": {"type": "string"}},
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_select_project",
                "UI-only: Load an existing project or bootstrap a new one from a 3-track starter template.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "template_id": {"type": "string"},
                    },
                },
                meta=app_only_meta,
            ),
            _make_tool(
                "app_bind_uploaded_anchor",
                "UI-only: Register a locally uploaded file (inside allowed roots) into project anchors and optionally sync to /v1/assets.",
                {
                    "type": "object",
                    "required": ["local_path", "name"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "local_path": {"type": "string"},
                        "name": {"type": "string"},
                        "asset_type": {"type": "string", "default": "image"},
                        "crop_mode": {"type": "string", "default": "crop"},
                        "sync_cloud": {"type": "boolean", "default": False},
                    },
                },
                meta=app_only_meta,
            ),
        ]

    async def handle_tool_call(self, name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
        args = dict(arguments or {})
        try:
            if name == "open_video_studio":
                snap = await self.get_studio_snapshot(args.get("project_id"), fetch_remote=True)
                return _json_result({"ok": True, "view": "studio", "snapshot": snap})

            if name == "avt_list_projects":
                projects = self.projects.list_projects(
                    scan_disk=True,
                    track=args.get("track"),
                    limit=int(args.get("limit") or 20),
                )
                next_step = (
                    f"Resume a project by passing project_id='{projects[0]['project_id']}' to avt_status, open_video_studio, avt_update_shot, or avt_run_shots."
                    if projects
                    else "No existing projects found. Call avt_create_project to start a new video project."
                )
                return _json_result(
                    {
                        "ok": True,
                        "count": len(projects),
                        "projects_root": str(self.projects.default_projects_root.resolve()),
                        "projects": projects,
                        "recommended_next_step": next_step,
                    }
                )

            if name in ("avt_doctor", "app_run_doctor"):
                report = await self.run_doctor(
                    test_connectivity=bool(args.get("test_connectivity", True)),
                    auto_cleanup_tmp=bool(args.get("auto_cleanup_tmp", False)),
                    project_id=args.get("project_id"),
                )
                return _json_result(report)

            if name == "app_test_connectivity":
                ping = await self.client.test_connectivity(station=args.get("station"))
                return _json_result(ping)

            if name == "avt_status":
                snap = await self.get_studio_snapshot(args.get("project_id"), fetch_remote=True)
                return _json_result(
                    {
                        "ok": True,
                        "auth": snap["auth"],
                        "quota": snap["quota"],
                        "remote_error": snap["remote_error"],
                        "guardrails": snap["guardrails"],
                        "ffmpeg": snap["ffmpeg"],
                        "recent_projects": snap["recent_projects"],
                        "active_project_summary": (
                            _summarize_project_compact(snap["active_project"])
                            if snap["active_project"]
                            else None
                        ),
                    }
                )

            if name == "avt_login":
                station = args.get("station") or self.auth_store.get_active_station()
                sess = None
                if args.get("start_browser_auth", True):
                    sess = self.browser_auth.start_session(station=station)
                return _json_result(
                    {
                        "ok": True,
                        "view": "login",
                        "auth": self.auth_store.get_public_status(),
                        "browser_session": sess,
                        "note": "请在 Antigravity Video Studio 面板内完成一键网页授权或私密粘贴 API Key，切勿在聊天框中发送明文密钥。",
                    }
                )

            if name in ("avt_guardrails", "app_update_guardrails"):
                auth_st = self.auth_store.get_public_status()
                kwargs: dict[str, Any] = {"currency": auth_st["currency"]}
                for k in ("min_balance_floor", "default_project_budget", "require_pilot_for_long_projects", "pilot_shot_threshold"):
                    if k in args:
                        kwargs[k] = args[k]
                cfg = self.budget_guard.update_config(**kwargs) if len(kwargs) > 1 else self.budget_guard.get_config()
                return _json_result({"ok": True, "guardrails": cfg.to_dict()})

            if name == "avt_create_project":
                if not args.get("title") or not args.get("chapters"):
                    raise AVTError(
                        "INVALID_PARAMETER",
                        "avt_create_project requires non-empty 'title' and 'chapters'.",
                        fix_hint="Provide title (string) and chapters (non-empty array of {chapter_id, title, shots}).",
                        next_action="Retry avt_create_project with valid title and at least one chapter & shot.",
                    )
                proj, pdir = self.projects.create_or_update_project(
                    title=str(args["title"]),
                    slug=args.get("slug"),
                    track=str(args.get("track") or "education"),
                    aspect_ratio=str(args.get("aspect_ratio") or "16:9"),
                    resolution=str(args.get("resolution") or "1080p"),
                    budget_limit=args.get("budget_limit"),
                    chapters=args.get("chapters"),
                    anchors=args.get("anchors"),
                )
                self.media_daemon.register_root(pdir)
                auth_st = self.auth_store.get_public_status()
                validation = validate_storyboard(proj, budget_guard=self.budget_guard, currency=auth_st["currency"])

                animatic_payload: dict[str, Any] | None = None
                if bool(args.get("auto_animatic", False)) and validation["valid"]:
                    anim_res = str(args.get("animatic_resolution") or "720p")
                    animatic_payload = await asyncio.to_thread(
                        compose_animatic_preview,
                        project=proj,
                        project_dir=pdir,
                        fps=24,
                        resolution=anim_res,
                    )
                    proj.setdefault("deliverables", {})["animatic_mp4"] = animatic_payload["animatic_mp4"]
                    append_ledger_entry(
                        proj,
                        operation="animatic_dry_run",
                        model="code:animatic_card",
                        amount=0.0,
                        currency=auth_st["currency"],
                        resolution=anim_res,
                        simulated=True,
                        note=f"$0 预演片自动合成（{animatic_payload['shots_rendered']} 镜，{animatic_payload['duration']}s）",
                    )
                    self.projects.save_project(proj, pdir)
                    animatic_payload["animatic_mp4_url"] = self.media_daemon.media_url_for(
                        animatic_payload["animatic_mp4"]
                    )
                    animatic_payload["srt_path_url"] = self.media_daemon.media_url_for(animatic_payload["srt_path"])
                    animatic_payload["vtt_path_url"] = self.media_daemon.media_url_for(animatic_payload["vtt_path"])

                resp_body: dict[str, Any] = {
                    "ok": True,
                    "project_id": proj["project_id"],
                    "project_dir": str(pdir),
                    "cost_estimate": validation["cost_estimate"],
                    "validation": {
                        "valid": validation["valid"],
                        "blocking_errors": validation["blocking_errors"],
                        "warnings": validation["warnings"],
                        "summary": validation["summary"],
                    },
                    "project_summary": _summarize_project_compact(proj),
                    "recommended_next_step": _recommend_next_step_from_validation(
                        validation,
                        proj["project_id"],
                        animatic_ready=animatic_payload is not None,
                    ),
                }
                if animatic_payload is not None:
                    resp_body["animatic"] = animatic_payload
                return _json_result(resp_body)

            if name in ("avt_validate_storyboard", "app_validate_storyboard"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                auth_st = self.auth_store.get_public_status()
                avail_bal = None
                if auth_st["authenticated"]:
                    try:
                        avail_bal = (await self.client.get_quota())["available_balance"]
                    except Exception:
                        pass
                val = validate_storyboard(
                    proj,
                    budget_guard=self.budget_guard,
                    currency=auth_st["currency"],
                    available_balance=avail_bal,
                )
                return _json_result(
                    {
                        "ok": True,
                        "project_id": proj["project_id"],
                        "validation": val,
                        "recommended_next_step": _recommend_next_step_from_validation(val, proj["project_id"]),
                    }
                )

            if name == "avt_prepare_anchor":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                anchor_id = str(args["anchor_id"])
                asset_type = str(args.get("asset_type") or "image")
                crop_mode = str(args.get("crop_mode") or "crop")
                assets_dir = pdir / "assets"
                assets_dir.mkdir(parents=True, exist_ok=True)
                auth_st = self.auth_store.get_public_status()

                local_path: Path
                gen_meta: dict[str, Any] | None = None
                if args.get("local_path"):
                    src = Path(str(args["local_path"])).resolve()
                    if not src.exists():
                        raise FileNotFoundError(f"Anchor source file not found: {src}")
                    local_path = assets_dir / src.name
                    if src != local_path:
                        atomic_copy_file(src, local_path)
                elif args.get("generate_prompt"):
                    ar = str(proj.get("aspect_ratio") or "16:9")
                    size_map = {"16:9": "1920x1080", "9:16": "1080x1920", "21:9": "2520x1080", "1:1": "1024x1024"}
                    out_img = assets_dir / f"{anchor_id}_generated.png"
                    gen_meta = await self.client.generate_image(
                        prompt=str(args["generate_prompt"]),
                        output_path=out_img,
                        model=str(args.get("image_model") or "seedream-5.5"),
                        size=size_map.get(ar, "1920x1080"),
                    )
                    append_ledger_entry(
                        proj,
                        operation="image_anchor",
                        model=str(args.get("image_model") or "seedream-5.5"),
                        amount=float(gen_meta.get("charged_amount") or 0.0),
                        currency=auth_st["currency"],
                        resolution=size_map.get(ar, "1920x1080"),
                        note=f"定妆图/首帧锚点生成: {anchor_id}",
                    )
                    self.projects.save_project(proj, pdir)
                    local_path = out_img
                else:
                    raise ValueError("请提供 local_path（本地已有素材）或 generate_prompt（生成定妆图）。")

                if asset_type == "image" and crop_mode in ("crop", "blur_pad"):
                    local_path = crop_image_for_aspect(
                        local_path,
                        str(proj.get("aspect_ratio") or "16:9"),
                        mode=crop_mode,
                        output_path=assets_dir / f"{anchor_id}_adapted.png",
                    )

                cloud_info: dict[str, Any] = {}
                if args.get("upload_to_cloud", True) and self.auth_store.get_api_key():
                    cloud_info = await self.client.upload_and_register_asset(local_path, asset_type=asset_type)

                anchor = {
                    "anchor_id": anchor_id,
                    "name": str(args["name"]),
                    "asset_type": asset_type,
                    "local_path": str(local_path.resolve()),
                    "sha256": cloud_info.get("sha256") or compute_file_sha256(local_path),
                    "asset_id": cloud_info.get("asset_id"),
                    "reused_from_cache": cloud_info.get("reused_from_cache", False),
                    "crop_mode": crop_mode,
                    "aspect_ratio": proj.get("aspect_ratio", "16:9"),
                    "status": "available" if cloud_info.get("asset_id") else "local_ready",
                }
                proj, pdir = self.projects.add_or_update_anchor(str(pdir), anchor)
                anchor["media_url"] = self.media_daemon.media_url_for(local_path)
                return _json_result({"ok": True, "anchor": anchor, "generated": gen_meta})

            if name == "avt_update_shot":
                pid = args.get("project_id")
                shot_id = args.get("shot_id")
                updated_shot = None
                if args.get("updates") and shot_id:
                    updated_shot = self.projects.update_shot_5d(pid, str(shot_id), dict(args["updates"]))
                if args.get("select_take_number") is not None and shot_id:
                    updated_shot = self.projects.select_take(pid, str(shot_id), int(args["select_take_number"]))
                if args.get("move_direction") and shot_id:
                    self.projects.reorder_shots(pid, move_shot_id=str(shot_id), direction=str(args["move_direction"]))
                proj, _ = self.projects.load_project(pid)
                if updated_shot is None and shot_id:
                    _, updated_shot, _ = self.projects.find_shot(proj, str(shot_id))
                return _json_result(
                    {
                        "ok": True,
                        "shot": updated_shot,
                        "project_summary": _summarize_project_compact(proj),
                    }
                )

            if name == "avt_render_motion_shot":
                if args.get("shot_id"):
                    proj, pdir = self.projects.load_project(args.get("project_id"))
                    self.media_daemon.register_root(pdir)
                    _, shot, _ = self.projects.find_shot(proj, str(args["shot_id"]))
                    if args.get("template"):
                        shot["motion_template"] = str(args["template"])
                    if args.get("payload"):
                        shot["motion_payload"] = dict(args["payload"])
                    if args.get("duration"):
                        shot["duration"] = float(args["duration"])
                    shot["kind"] = "motion_card"
                    res = await self.projects.execute_single_shot(
                        project=proj,
                        project_dir=pdir,
                        shot=shot,
                        previous_shot=None,
                        client=None,
                        budget_guard=self.budget_guard,
                        force_reroll=True,
                    )
                    tk = res.get("take") or {}
                    if tk.get("local_video_path"):
                        tk["media_url"] = self.media_daemon.media_url_for(tk["local_video_path"])
                    return _json_result({"ok": True, "result": res})

                raw_out = args.get("output_path")
                if raw_out:
                    out_p = Path(str(raw_out)).resolve()
                    if ".." in Path(str(raw_out)).parts:
                        raise ValueError("output_path must not contain '..' path traversal segments.")
                else:
                    out_p = self.data_dir / "motion_preview.mp4"
                res = await asyncio.to_thread(
                    render_motion_card,
                    template=str(args.get("template") or "formula_steps"),
                    payload=dict(args.get("payload") or {}),
                    output_path=out_p,
                    duration=float(args.get("duration") or 4.0),
                    aspect_ratio=str(args.get("aspect_ratio") or "16:9"),
                    resolution=str(args.get("resolution") or "1080p"),
                    fps=60,
                )
                res["media_url"] = self.media_daemon.media_url_for(out_p)
                return _json_result({"ok": True, "render": res})

            if name in ("avt_preview_animatic", "app_preview_animatic"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                auth_st = self.auth_store.get_public_status()
                anim = await asyncio.to_thread(
                    compose_animatic_preview,
                    project=proj,
                    project_dir=pdir,
                    bgm_path=Path(args["bgm_path"]) if args.get("bgm_path") else None,
                    bgm_volume=float(args.get("bgm_volume") or 0.14),
                    fps=int(args.get("fps") or 24),
                    resolution=str(args.get("resolution") or "720p"),
                )
                proj.setdefault("deliverables", {})["animatic_mp4"] = anim["animatic_mp4"]
                append_ledger_entry(
                    proj,
                    operation="animatic_dry_run",
                    model="code:animatic_card",
                    amount=0.0,
                    currency=auth_st["currency"],
                    resolution=str(args.get("resolution") or "720p"),
                    simulated=True,
                    note=f"$0 免费预演片合成（共 {anim['shots_rendered']} 镜，{anim['duration']}s）",
                )
                self.projects.save_project(proj, pdir)
                anim["animatic_mp4_url"] = self.media_daemon.media_url_for(anim["animatic_mp4"])
                anim["srt_path_url"] = self.media_daemon.media_url_for(anim["srt_path"])
                anim["vtt_path_url"] = self.media_daemon.media_url_for(anim["vtt_path"])
                payload: dict[str, Any] = {
                    "ok": True,
                    "animatic": anim,
                    "recommended_next_step": (
                        f"Call open_video_studio(project_id='{proj['project_id']}') so the user can review the $0 Animatic, "
                        f"then run avt_run_shots(project_id='{proj['project_id']}', draft=True) once timing is approved."
                    ),
                }
                if name == "app_preview_animatic":
                    payload["project"] = self._enrich_project_urls(proj, pdir)
                else:
                    payload["project_summary"] = _summarize_project_compact(proj)
                return _json_result(payload)

            if name == "avt_run_shots":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                if args.get("approve_pilot"):
                    proj["pilot_approved"] = True
                    self.projects.save_project(proj, pdir)
                auth_st = self.auth_store.get_public_status()
                avail_bal: float | None = None
                if auth_st["authenticated"] and not args.get("dry_run"):
                    try:
                        q = await self.client.get_quota()
                        avail_bal = q["available_balance"]
                    except Exception:
                        pass
                run_res = await self.projects.run_shots(
                    project_id_or_dir=str(pdir),
                    client=self.client if auth_st["authenticated"] else None,
                    budget_guard=self.budget_guard,
                    shot_ids=args.get("shot_ids"),
                    chapter_id=args.get("chapter_id"),
                    pilot_only=bool(args.get("pilot_only", False)),
                    override_draft=args.get("draft"),
                    force_reroll=bool(args.get("force_reroll", False)),
                    dry_run=bool(args.get("dry_run", False)),
                    concurrency=int(args.get("concurrency") or 3),
                    currency=auth_st["currency"],
                    available_balance=avail_bal,
                )
                proj, pdir = self.projects.load_project(str(pdir))
                summary = _summarize_project_compact(proj)
                all_done = summary["total_shots"] > 0 and summary["succeeded_shots"] == summary["total_shots"]
                has_drafts = any(
                    (s.get("takes") and s["takes"][s["active_take_index"]].get("is_draft"))
                    for ch in (proj.get("chapters") or [])
                    for s in (ch.get("shots") or [])
                    if s.get("takes") and 0 <= int(s.get("active_take_index", -1)) < len(s["takes"])
                )
                paused_reason = next(
                    (r.get("reason") for r in run_res.get("results") or [] if r.get("status") == "paused_budget" and r.get("reason")),
                    None,
                )
                if run_res.get("paused_budget") or paused_reason:
                    next_step = f"Run paused ({paused_reason or 'budget_guardrail'}). Check avt_status / avt_guardrails or confirm pilot before resuming."
                elif has_drafts:
                    next_step = (
                        f"Open open_video_studio(project_id='{proj['project_id']}') to review 480p drafts, then call "
                        f"avt_upgrade_draft(project_id='{proj['project_id']}', shot_id=...) on winning Takes before avt_compose_video."
                    )
                elif all_done:
                    next_step = f"All shots succeeded. Call avt_compose_video(project_id='{proj['project_id']}') to master final MP4/SRT/VTT deliverables."
                else:
                    next_step = f"Inspect remaining pending/failed shots and resume via avt_run_shots(project_id='{proj['project_id']}')."
                return _json_result(
                    {
                        "ok": True,
                        "run": run_res,
                        "project_summary": summary,
                        "recommended_next_step": next_step,
                        "project": self._enrich_project_urls(proj, pdir),
                    }
                )

            if name in ("avt_cancel_run", "app_cancel_run"):
                res = await self.projects.cancel_project_run(
                    args.get("project_id"),
                    client=self.client if self.auth_store.get_api_key() else None,
                )
                proj, pdir = self.projects.load_project(args.get("project_id"))
                out: dict[str, Any] = {"ok": True, "cancelled": res}
                if name == "app_cancel_run":
                    out["project"] = self._enrich_project_urls(proj, pdir)
                return _json_result(out)

            if name in ("avt_upgrade_draft", "app_upgrade_draft_shot"):
                auth_st = self.auth_store.get_public_status()
                avail_bal = None
                if auth_st["authenticated"]:
                    try:
                        avail_bal = (await self.client.get_quota())["available_balance"]
                    except Exception:
                        pass
                res = await self.projects.upgrade_draft_shot(
                    project_id_or_dir=args.get("project_id"),
                    shot_id=str(args["shot_id"]),
                    client=self.client,
                    budget_guard=self.budget_guard,
                    target_resolution=str(args.get("target_resolution") or "1080p"),
                    currency=auth_st["currency"],
                    available_balance=avail_bal,
                )
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "upgrade": res, "project": self._enrich_project_urls(proj, pdir)})

            if name in ("avt_extract_frame", "app_extract_cover", "app_chain_last_frame"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                shot_id = str(args["shot_id"])
                action = "chain_to_next" if (name == "app_chain_last_frame" or args.get("action") == "chain_to_next") else "cover"
                if action == "chain_to_next":
                    chained = await asyncio.to_thread(self.projects.chain_last_frame_to_next, str(pdir), shot_id)
                    proj, pdir = self.projects.load_project(str(pdir))
                    chained["media_url"] = self.media_daemon.media_url_for(chained["last_frame_path"])
                    return _json_result({"ok": True, "chained": chained, "project": self._enrich_project_urls(proj, pdir)})

                _, shot, _ = self.projects.find_shot(proj, shot_id)
                takes = shot.get("takes") or []
                idx = int(shot.get("active_take_index", len(takes) - 1))
                if not takes or not (0 <= idx < len(takes)) or not takes[idx].get("local_video_path"):
                    raise FileNotFoundError(f"镜头 {shot_id} 尚无本地成片，无法抽取高清封面帧。")
                cover_out = pdir / "exports" / f"{proj['slug']}_{shot_id}_cover.jpg"
                await asyncio.to_thread(
                    extract_video_frame,
                    Path(takes[idx]["local_video_path"]),
                    cover_out,
                    timestamp=args.get("timestamp"),
                )
                proj.setdefault("deliverables", {})["cover_jpg"] = str(cover_out.resolve())
                self.projects.save_project(proj, pdir)
                return _json_result(
                    {
                        "ok": True,
                        "cover_jpg": str(cover_out.resolve()),
                        "cover_jpg_url": self.media_daemon.media_url_for(cover_out),
                        "project": self._enrich_project_urls(proj, pdir),
                    }
                )

            if name in ("avt_compose_video", "app_compose_project"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                deliv = await asyncio.to_thread(
                    compose_project_video,
                    project=proj,
                    project_dir=pdir,
                    fps=int(args.get("fps") or 30),
                    bgm_path=Path(args["bgm_path"]) if args.get("bgm_path") else None,
                    bgm_volume=float(args.get("bgm_volume") or 0.14),
                    enable_loudnorm=bool(args.get("enable_loudnorm", True)),
                    burn_subtitles=bool(args.get("burn_subtitles", True)),
                    export_chapter_packs=bool(args.get("export_chapter_packs", True)),
                    platform_preset=args.get("platform_preset"),
                )
                # Preserve animatic_mp4 if already generated
                prev_anim = (proj.get("deliverables") or {}).get("animatic_mp4")
                if prev_anim and not deliv.get("animatic_mp4"):
                    deliv["animatic_mp4"] = prev_anim
                proj["deliverables"] = deliv
                self.projects.save_project(proj, pdir)
                enriched = self._enrich_project_urls(proj, pdir)
                comp_resp: dict[str, Any] = {
                    "ok": True,
                    "project_id": proj["project_id"],
                    "deliverables": enriched["deliverables"],
                    "project_summary": _summarize_project_compact(proj),
                    "recommended_next_step": (
                        f"Present exported file paths (subtitled_mp4, clean_mp4, srt_path, vtt_path, cover_jpg) and call "
                        f"open_video_studio(project_id='{proj['project_id']}') so the user can preview or save copies to Desktop."
                    ),
                }
                if name == "app_compose_project":
                    comp_resp["project"] = enriched
                return _json_result(comp_resp)

            if name == "avt_cost_ledger":
                proj, _ = self.projects.load_project(args.get("project_id"))
                auth_st = self.auth_store.get_public_status()
                ledger = summarize_cost_ledger(proj, currency=auth_st["currency"])
                return _json_result({"ok": True, "project_id": proj["project_id"], "cost_ledger": ledger})

            if name == "avt_colab_voice_script":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                if args.get("bind_manifest_path"):
                    bound = bind_voice_results_to_project(proj, Path(str(args["bind_manifest_path"])))
                    self.projects.save_project(proj, pdir)
                    return _json_result(
                        {
                            "ok": True,
                            "bound": bound,
                            "project_summary": _summarize_project_compact(proj),
                        }
                    )
                bundle = build_colab_voice_bundle(
                    project=proj,
                    reference_audio_filename=str(args.get("reference_audio_filename") or "teacher_voice_8s.wav"),
                    reference_transcript=str(args.get("reference_transcript") or ""),
                    engine=str(args.get("engine") or "cosyvoice2"),
                    output_dir=pdir / "assets" / "colab_voice",
                )
                # Keep LLM response token-friendly by omitting full Python script unless requested inline
                if not args.get("include_script_inline", False):
                    bundle = {k: v for k, v in bundle.items() if k != "script"}
                return _json_result({"ok": True, "colab_voice": bundle})

            # --- APP_ONLY Handlers ---
            if name == "app_save_api_key":
                self.auth_store.save_api_key(str(args["api_key"]), station=args.get("station"))
                snap = await self.get_studio_snapshot(fetch_remote=True)
                return _json_result({"ok": True, "snapshot": snap})

            if name == "app_switch_station":
                self.auth_store.switch_station(str(args["station"]))
                snap = await self.get_studio_snapshot(fetch_remote=True)
                return _json_result({"ok": True, "snapshot": snap})

            if name == "app_start_browser_auth":
                sess = self.browser_auth.start_session(station=args.get("station"))
                return _json_result({"ok": True, "session": sess})

            if name == "app_poll_browser_auth":
                polled = self.browser_auth.poll_session(str(args["session_id"]))
                snap = await self.get_studio_snapshot(fetch_remote=(polled.get("status") == "completed"))
                return _json_result({"ok": True, "session": polled, "snapshot": snap})

            if name == "app_logout":
                self.auth_store.logout(args.get("station"))
                snap = await self.get_studio_snapshot(fetch_remote=False)
                return _json_result({"ok": True, "snapshot": snap})

            if name == "app_refresh_studio":
                snap = await self.get_studio_snapshot(
                    args.get("project_id"),
                    fetch_remote=bool(args.get("fetch_remote", True)),
                )
                return _json_result({"ok": True, "snapshot": snap})

            if name == "app_update_shot":
                shot = self.projects.update_shot_5d(args.get("project_id"), str(args["shot_id"]), dict(args["updates"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "shot": shot, "project": self._enrich_project_urls(proj, pdir)})

            if name == "app_select_take":
                shot = self.projects.select_take(args.get("project_id"), str(args["shot_id"]), int(args["take_number"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "shot": shot, "project": self._enrich_project_urls(proj, pdir)})

            if name == "app_toggle_take_star":
                shot = self.projects.toggle_take_star(args.get("project_id"), str(args["shot_id"]), int(args["take_number"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "shot": shot, "project": self._enrich_project_urls(proj, pdir)})

            if name == "app_reorder_shots":
                proj, pdir = self.projects.reorder_shots(
                    args.get("project_id"),
                    chapter_id=args.get("chapter_id"),
                    ordered_shot_ids=args.get("ordered_shot_ids"),
                    move_shot_id=args.get("move_shot_id"),
                    direction=args.get("direction"),
                )
                return _json_result({"ok": True, "project": self._enrich_project_urls(proj, pdir)})

            if name == "app_reroll_shot":
                if args.get("updates"):
                    self.projects.update_shot_5d(args.get("project_id"), str(args["shot_id"]), dict(args["updates"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                _, shot, _ = self.projects.find_shot(proj, str(args["shot_id"]))
                prev_shot = self.projects.find_previous_shot(proj, str(args["shot_id"]))
                auth_st = self.auth_store.get_public_status()
                avail_bal = None
                if auth_st["authenticated"] and shot["kind"] == "ai_video":
                    try:
                        avail_bal = (await self.client.get_quota())["available_balance"]
                    except Exception:
                        pass
                res = await self.projects.execute_single_shot(
                    project=proj,
                    project_dir=pdir,
                    shot=shot,
                    previous_shot=prev_shot,
                    client=self.client if auth_st["authenticated"] else None,
                    budget_guard=self.budget_guard,
                    currency=auth_st["currency"],
                    available_balance=avail_bal,
                    override_draft=args.get("draft"),
                    is_pilot=True,
                    force_reroll=True,
                )
                proj, pdir = self.projects.load_project(str(pdir))
                return _json_result({"ok": True, "reroll": res, "project": self._enrich_project_urls(proj, pdir)})

            if name == "app_select_project":
                if args.get("template_id"):
                    tpl = next((t for t in STARTER_TEMPLATES if t["id"] == args["template_id"]), None)
                    if not tpl:
                        raise ValueError(f"Unknown template_id: {args['template_id']}")
                    proj, pdir = self.projects.create_or_update_project(
                        title=tpl["title"],
                        slug=tpl["id"],
                        track=tpl["track"],
                        aspect_ratio=tpl["aspect_ratio"],
                        resolution=tpl["resolution"],
                        budget_limit=tpl["budget_limit"],
                        chapters=tpl["chapters"],
                    )
                    snap = await self.get_studio_snapshot(str(pdir), fetch_remote=False)
                    return _json_result({"ok": True, "snapshot": snap})
                snap = await self.get_studio_snapshot(args.get("project_id"), fetch_remote=False)
                return _json_result({"ok": True, "snapshot": snap})

            if name == "app_bind_uploaded_anchor":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                raw_local = str(args["local_path"])
                src_path = Path(raw_local)
                # SECURITY: Restrict to files already inside allowed roots (project_dir or data_dir)
                if not self.media_daemon._is_path_allowed(src_path, raw_input=raw_local):
                    raise AVTError(
                        "PATH_NOT_ALLOWED",
                        "拒绝绑定受控目录之外的本地文件路径。",
                        fix_hint="请先通过面板拖拽上传至工程素材库或常驻 IP 库。",
                        next_action="使用面板上传区上传文件后再绑定。",
                        status_code=403,
                    )
                resolved_src = src_path.resolve()
                if not resolved_src.exists():
                    raise FileNotFoundError(f"Uploaded asset not found: {resolved_src}")
                # Copy into project assets/ if sourced from global IP library or uploads dir
                assets_dir = (pdir / "assets").resolve()
                assets_dir.mkdir(parents=True, exist_ok=True)
                if resolved_src.is_relative_to(assets_dir):
                    local_path = resolved_src
                else:
                    local_path = assets_dir / resolved_src.name
                    atomic_copy_file(resolved_src, local_path)

                asset_type = str(args.get("asset_type") or "image")
                aid = f"anc_{compute_file_sha256(local_path)[:8]}"
                cloud: dict[str, Any] = {}
                if args.get("sync_cloud") and self.auth_store.get_api_key():
                    cloud = await self.client.upload_and_register_asset(local_path, asset_type=asset_type)
                anchor = {
                    "anchor_id": aid,
                    "name": str(args["name"]),
                    "asset_type": asset_type,
                    "local_path": str(local_path),
                    "sha256": cloud.get("sha256") or compute_file_sha256(local_path),
                    "asset_id": cloud.get("asset_id"),
                    "reused_from_cache": cloud.get("reused_from_cache", False),
                    "crop_mode": str(args.get("crop_mode") or "crop"),
                    "aspect_ratio": proj.get("aspect_ratio", "16:9"),
                    "status": "available" if cloud.get("asset_id") else "local_ready",
                }
                proj, pdir = self.projects.add_or_update_anchor(str(pdir), anchor)
                return _json_result({"ok": True, "anchor": anchor, "project": self._enrich_project_urls(proj, pdir)})

            return _json_result(
                AVTError(
                    "UNKNOWN_TOOL",
                    f"Unknown tool: {name}",
                    fix_hint="Check the exact registered MCP tool name via tools/list.",
                    next_action="Use avt_status, avt_doctor, avt_create_project, avt_run_shots, or avt_compose_video.",
                ).to_response_dict()
            )
        except Exception as exc:
            if not isinstance(exc, (AVTError, AiTokenError, ValueError, KeyError, FileNotFoundError)):
                logger.exception("Tool %s failed", name)
            structured = classify_exception(exc)
            return _json_result(structured.to_response_dict())


def create_mcp_server(app: AVTStudioApp) -> Server:
    """Create MCP Server compatible with both mcp>=2.0 (callback kwargs) and mcp 1.x (decorators)."""

    def _build_resource_list() -> list[types.Resource]:
        return [
            types.Resource.model_validate(
                {
                    "uri": UI_RESOURCE_URI,
                    "name": "Antigravity Video Studio UI",
                    "description": "Commercial 3-column director workbench for AI video & course production.",
                    "mimeType": "text/html;profile=mcp-app",
                    "_meta": app.get_ui_resource_meta(),
                }
            )
        ]

    def _build_ui_text_contents(uri: Any) -> types.TextResourceContents:
        if str(uri) != UI_RESOURCE_URI:
            raise ValueError(f"Unknown resource URI: {uri}")
        return types.TextResourceContents.model_validate(
            {
                "uri": UI_RESOURCE_URI,
                "mimeType": "text/html;profile=mcp-app",
                "text": app.read_ui_html(),
                "_meta": app.get_ui_resource_meta(),
            }
        )

    if hasattr(Server, "list_resources"):
        server = Server("avt")

        @server.list_resources()
        async def list_resources() -> list[types.Resource]:
            return _build_resource_list()

        @server.read_resource()
        async def read_resource(uri: Any) -> str:
            return _build_ui_text_contents(uri).text

        @server.list_tools()
        async def list_tools() -> list[types.Tool]:
            return app.build_tool_list()

        @server.call_tool()
        async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
            return await app.handle_tool_call(name, arguments)

        return server

    async def on_list_resources(_ctx: Any, _params: Any) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=_build_resource_list())

    async def on_read_resource(_ctx: Any, params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        return types.ReadResourceResult(contents=[_build_ui_text_contents(params.uri)])

    async def on_list_tools(_ctx: Any, _params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=app.build_tool_list())

    async def on_call_tool(_ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        contents = await app.handle_tool_call(params.name, params.arguments)
        return types.CallToolResult(content=contents)

    return Server(
        "avt",
        version=SERVER_VERSION,
        on_list_resources=on_list_resources,
        on_read_resource=on_read_resource,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def _run_stdio(app: AVTStudioApp) -> None:
    server = create_mcp_server(app)
    try:
        init_opts = (
            server.create_initialization_options(NotificationOptions(), {})
            if hasattr(server, "create_initialization_options")
            else InitializationOptions(
                server_name="avt",
                server_version=SERVER_VERSION,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            )
        )
        async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, init_opts)
    finally:
        app.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Antigravity Video Studio (avt) MCP Server")
    parser.add_argument("--data_dir", default=str(Path.home() / ".gemini" / "config" / "plugin-data" / "avt"))
    parser.add_argument("--ui_html", default=None)
    parser.add_argument("--projects_root", default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )
    install_log_redaction("avt")

    app = AVTStudioApp(
        data_dir=Path(args.data_dir),
        ui_html_path=Path(args.ui_html) if args.ui_html else None,
        projects_root=Path(args.projects_root) if args.projects_root else None,
        start_media_daemon=True,
    )
    asyncio.run(_run_stdio(app))


if __name__ == "__main__":
    main()
