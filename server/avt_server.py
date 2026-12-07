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
from composer import PLATFORM_PRESETS, compose_animatic_preview, compose_project_video, extract_video_frame
from errors import AVTError, atomic_copy_file, classify_exception, cleanup_stale_tmp_files
from media_daemon import MediaDaemon
from motion_renderer import SUPPORTED_TEMPLATES, detect_cjk_font_info, render_motion_card, resolve_ffmpeg_bin
from project_engine import ProjectManager, append_ledger_entry, compile_shot_prompt, validate_storyboard
from redaction import install_log_redaction, redact_obj, redact_text

UI_RESOURCE_URI = "ui://avt/app.html"
SERVER_VERSION = "0.4.0"

logger = install_log_redaction("avt")

STARTER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "edu_chicken_rabbit", "track": "education", "badge": "教育精品课",
        "title": "60秒趣味讲题：鸡兔同笼抬脚魔法", "subtitle": "AI情景动画 + 纯代码分步竖式板书（16:9 横屏）",
        "aspect_ratio": "16:9", "resolution": "1080p", "budget_limit": 20.0,
        "chapters": [{
            "chapter_id": "ch01", "title": "第 1 章：情境引入与抬脚魔法",
            "shots": [
                {
                    "shot_id": "s01", "title": "农场清晨点名悬念", "kind": "ai_video", "duration": 10,
                    "model": "seedance-2.5", "mode": "reference", "resolution": "720p", "draft": True,
                    "action_prompt": "阳光明媚的卡通农场草地上，猫头鹰数学博士拿着木质点名板清点小鸡和小兔，小动物们好奇探头，营造轻松有趣的问题悬念。",
                    "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"], "camera": "中景缓推", "lighting": "温暖晨光柔和投影",
                    "dialogue": "农场里一共有 35 个头、94 只脚，到底有几只小鸡、几只小兔呢？", "sfx_prompt": "清脆鸟鸣与轻快木琴背景音",
                },
                {
                    "shot_id": "s02", "title": "吹哨抬脚魔法演绎", "kind": "ai_video", "duration": 12,
                    "model": "seedance-2.5", "mode": "reference", "resolution": "480p", "draft": True,
                    "action_prompt": "猫头鹰博士吹响金色口哨，草地上的小鸡齐刷刷抬起两只脚一屁股坐到草地上；白兔抬起两只前爪，稳稳用后腿站立并欢快招手。",
                    "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"], "camera": "中景平视缓推", "lighting": "通透日光立体质感",
                    "dialogue": "假如吹一声口哨，让每只动物都抬起 2 只脚——站着的就全是小兔子啦！", "sfx_prompt": "清脆口哨声配合欢快草地轻音乐",
                },
                {
                    "shot_id": "s03", "title": "分步竖式公式板书", "kind": "motion_card", "duration": 10,
                    "motion_template": "formula_steps",
                    "dialogue": "总共抬起 35 乘 2 等于 70 只脚，地上还剩 24 只脚，每只兔子留 2 只脚，所以兔子有 12 只！",
                    "motion_payload": {
                        "badge": "抬脚法 · 分步公式推导", "title": "鸡兔同笼：35 个头，94 只脚",
                        "steps": [
                            {"expr": "① 全部抬起 2 只脚：35 × 2 = 70 (只)", "note": "小鸡 0 只脚着地，每只兔子还剩 2 只脚"},
                            {"expr": "② 地上剩下的脚：94 - 70 = 24 (只)", "note": "剩下的脚全都是小兔子的后腿！"},
                            {"expr": "③ 兔子数量：24 ÷ (4 - 2) = 12 (只)", "note": "小鸡数量 = 35 - 12 = 23 (只)"},
                        ],
                        "takeaway": "吹哨齐抬两只脚，剩脚除以二得兔！",
                    },
                },
                {
                    "shot_id": "s04", "title": "随堂互动与口诀收尾", "kind": "motion_card", "duration": 8,
                    "motion_template": "quiz_recap",
                    "dialogue": "考考你：如果变成 20 个头、54 只脚，小兔子有几只？记住口诀秒出答案！",
                    "motion_payload": {
                        "question": "举一反三：20 个头、54 只脚，兔子有几只？",
                        "answer": "(54 - 20×2) ÷ 2 = 7 只小兔，13 只小鸡！",
                        "recap": "总脚减假设，差额除腿差，3 秒解鸡兔同笼！",
                    },
                },
            ],
        }],
    },
    {
        "id": "ecom_thermos_ad", "track": "ecommerce", "badge": "商品带货广告",
        "title": "15秒痛点带货：纯钛轻量保温杯", "subtitle": "9:16 竖屏抖音安全区 · 480p样片先验 + 参数/价格卡",
        "aspect_ratio": "9:16", "resolution": "1080p", "budget_limit": 15.0,
        "chapters": [{
            "chapter_id": "ch01", "title": "第 1 章：15秒黄金带货结构",
            "shots": [
                {
                    "shot_id": "s01", "title": "前3秒痛点强钩子", "kind": "ai_video", "duration": 5,
                    "model": "seedance-2.5", "mode": "first_frame", "resolution": "480p", "draft": True,
                    "action_prompt": "通勤地铁场景中，白领皱眉拎起沉重发锈的普通不锈钢杯，随后画面顺滑切换为单手轻盈托起银色磨砂纯钛保温杯，水滴沿杯壁滑落。",
                    "style_tags": ["商业广告质感", "高清微距流光"], "camera": "近景快速切镜", "lighting": "高级冷暖撞色棚拍光",
                    "dialogue": "每天背个半斤重的不锈钢杯，泡咖啡还有铁锈味？试试这支羽量纯钛杯！", "sfx_prompt": "清脆金属弹指声与动感节拍鼓点",
                },
                {
                    "shot_id": "s02", "title": "核心卖点胶囊拆解", "kind": "motion_card", "duration": 5,
                    "motion_template": "spec_callout", "dialogue": "99.9%纯钛抑菌内胆，泡茶泡咖啡零串味，整杯仅重 185 克！",
                    "motion_payload": {
                        "brand": "TI-LITE 旗舰纯钛系列", "title": "为什么大家都换纯钛杯？",
                        "specs": ["99.9% 医用级纯钛抑菌内胆", "仅重 185g 比手机更轻盈", "24小时长效锁温保冰", "咖啡/牛奶/中药全能不串味"],
                    },
                },
                {
                    "shot_id": "s03", "title": "限时到手价 CTA 收尾", "kind": "motion_card", "duration": 5,
                    "motion_template": "price_cta", "dialogue": "今天直播间立减 120，到手只要 179，还送原装杯刷与运费险！",
                    "motion_payload": {
                        "headline": "旗舰源头直降 · 限时福利", "original_price": "¥299", "deal_price": "¥179",
                        "perks": ["顺丰包邮", "30天免费试用", "赠定制硅胶底垫"], "cta_text": "点击下方小黄车 · 锁定纯钛体验 →",
                    },
                },
            ],
        }],
    },
    {
        "id": "cg_boss_awakening", "track": "game_cg", "badge": "游戏 CG 过场",
        "title": "宽银幕 Boss 登场：深渊领主苏醒", "subtitle": "21:9 电影画幅 · 尾帧无缝续接 + 烫金章节黑幕",
        "aspect_ratio": "21:9", "resolution": "1080p", "budget_limit": 30.0,
        "chapters": [{
            "chapter_id": "ch01", "title": "Act I：苍穹坠落之夜",
            "shots": [
                {
                    "shot_id": "s01", "title": "电影章节黑幕字卡", "kind": "motion_card", "duration": 4,
                    "motion_template": "cinematic_title", "dialogue": "千年封印崩裂之夜，深渊王座再次苏醒。",
                    "motion_payload": {"chapter_label": "ACT I  ·  THE ECLIPSE", "title": "苍穹坠落之夜", "subtitle": "深渊领主 · 阿尔托斯 登场", "dialogue": "“凡人，你们惊扰了沉睡千年的灰烬。”"},
                },
                {
                    "shot_id": "s02", "title": "蓄力：黑曜石王座裂缝燃火", "kind": "ai_video", "duration": 6,
                    "model": "seedance-2.5", "mode": "text_to_video", "resolution": "480p", "draft": True,
                    "action_prompt": "暴风雪中的破碎哥特圣殿中央，身披黑曜石重甲的巨型深渊领主缓缓抬头，面甲缝隙燃起灼热熔岩金光，地面石砖在威压下寸寸龟裂并悬浮起火星。",
                    "style_tags": ["UE5 暗黑写实", "电影宽银幕史诗"], "camera": "低机位仰拍缓慢推进", "lighting": "冰冷月光与熔岩逆光强对比",
                    "dialogue": "凡人，你们惊扰了沉睡千年的灰烬。", "sfx_prompt": "沉重管风琴低鸣、金属甲胄摩擦与低频震动",
                },
                {
                    "shot_id": "s03", "title": "爆发：尾帧续接巨剑斩裂苍穹", "kind": "ai_video", "duration": 6,
                    "model": "seedance-2.5", "mode": "first_frame", "resolution": "480p", "draft": True,
                    "chain_from_previous_last_frame": True,
                    "action_prompt": "承接上一帧姿态，深渊领主轰然拔出燃烧着炽白烈焰的巨型符文大剑，猛力劈向大地，冲击波将四周积雪与尘雾环形震散，镜头轻微震颤。",
                    "style_tags": ["UE5 暗黑写实", "高燃粒子爆发"], "camera": "环绕半圆加速拉远", "lighting": "烈焰爆闪高动态光影",
                    "dialogue": "", "sfx_prompt": "巨剑出鞘轰鸣、烈焰爆燃与交响铜管高潮",
                },
            ],
        }],
    },
    {
        "id": "edu_course_45m", "track": "education", "badge": "多章节长课",
        "title": "多章节精品网课：牛顿三大定律全解析", "subtitle": "首章试拍护栏 + 章节增量秒拼 + MP4 章节书签",
        "aspect_ratio": "16:9", "resolution": "1080p", "budget_limit": 80.0,
        "chapters": [
            {
                "chapter_id": "ch01", "title": "第 1 章：惯性定律与太空飞船实验",
                "shots": [
                    {
                        "shot_id": "c1_s01", "title": "太空无摩擦滑行动画", "kind": "ai_video", "duration": 8,
                        "model": "seedance-2.5", "mode": "text_to_video", "resolution": "480p", "draft": True,
                        "action_prompt": "深邃星空中，一艘可爱的科普小飞船关闭推进器后依然沿着直线匀速平稳滑行，宇航员老师挥手示意没有外力也能一直前进。",
                        "style_tags": ["科普 3D 扁平动画", "清晰高对比"], "camera": "横移跟随镜头", "lighting": "科幻星空柔光",
                        "dialogue": "关闭发动机后飞船为什么不会停下来？这就是牛顿第一定律——惯性！", "sfx_prompt": "轻柔科幻电子铺底音乐",
                    },
                    {
                        "shot_id": "c1_s02", "title": "牛顿第一定律核心图谱", "kind": "motion_card", "duration": 8,
                        "motion_template": "concept_diagram", "dialogue": "一切物体在不受外力时，总保持静止或匀速直线运动状态。",
                        "motion_payload": {
                            "title": "牛顿第一定律（惯性定律）", "subtitle": "力不是维持运动的原因，而是改变运动状态的原因",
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
                "chapter_id": "ch02", "title": "第 2 章：F = ma 定量推导与例题",
                "shots": [{
                    "shot_id": "c2_s01", "title": "F=ma 分步推导板书", "kind": "motion_card", "duration": 10,
                    "motion_template": "formula_steps", "dialogue": "推力越大加速度越大，质量越大加速度越小，合起来就是最经典的 F 等于 ma！",
                    "motion_payload": {
                        "badge": "牛顿第二定律 · 力学核心", "title": "加速度与力、质量的定量关系",
                        "steps": [
                            {"expr": "① 质量不变时：a ∝ F（推力翻倍，加速翻倍）", "note": "控制变量法实验结论一"},
                            {"expr": "② 推力不变时：a ∝ 1 / m（车越重越难推）", "note": "控制变量法实验结论二"},
                            {"expr": "③ 国际单位统一：F = m · a（1 N = 1 kg·m/s²）", "note": "矢量同向、瞬时对应、独立作用"},
                        ],
                        "takeaway": "力是加速度之因，F = ma 瞬时同向！",
                    },
                }],
            },
        ],
    },
]

_STR = {"type": "string"}
_BOOL = {"type": "boolean"}
_NUM = {"type": "number"}
_INT = {"type": "integer"}
_OBJ = {"type": "object"}
_STATIONS_ENUM = {"type": "string", "enum": ["cn", "global"]}
_AR_ENUM = {"type": "string", "enum": ["16:9", "9:16", "21:9", "1:1"], "default": "16:9"}
_RES_ENUM = {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "720p"}


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


_SHOT_ITEM_SCHEMA = _schema({
    "shot_id": {**_STR, "description": "Unique shot identifier within project (e.g. 's01', 'c1_s02')."},
    "title": {**_STR, "description": "Short human-readable shot title."},
    "kind": {"type": "string", "enum": ["ai_video", "motion_card"], "description": "'ai_video' uses aitoken video models; 'motion_card' renders $0.00 pure-code 60fps graphics."},
    "duration": {"type": "number", "minimum": 1, "maximum": 30, "default": 5, "description": "Shot duration in seconds (AI recommended: 4-12s)."},
    "model": {**_STR, "default": "seedance-2.5", "description": "Video model ID (seedance-2.5, seedance-2.0, seedance-flash, wan-3.0)."},
    "mode": {"type": "string", "enum": ["text_to_video", "first_frame", "first_last_frame", "reference"], "default": "text_to_video"},
    "resolution": _RES_ENUM,
    "draft": {**_BOOL, "default": True, "description": "True = 480p low-cost preview; upgrade winners to 1080p via avt_upgrade_draft."},
    "chain_from_previous_last_frame": {**_BOOL, "default": False, "description": "Feed previous shot's tail frame as this shot's first_frame."},
    "anchor_ids": {"type": "array", "items": _STR, "description": "List of anchor_ids registered via avt_prepare_anchor."},
    "voice_anchor_id": {**_STR, "description": "Optional audio anchor_id (requires at least one visual anchor!)."},
    "action_prompt": {**_STR, "description": "Concrete start-to-end physical motion description."},
    "style_tags": {"type": "array", "items": _STR, "description": "Visual style capsules."},
    "camera": {**_STR, "description": "Simple purposeful camera direction (e.g. '中景缓推')."},
    "lighting": {**_STR, "description": "Lighting atmosphere (e.g. '温暖晨光柔和投影')."},
    "dialogue": {**_STR, "description": "Exact spoken line synced across AI audio, Colab voice clone & ASS/SRT/VTT subtitles."},
    "sfx_prompt": {**_STR, "description": "Ambient SFX and score cue."},
    "no_embedded_text": {**_BOOL, "default": True, "description": "Keep true to prevent garbled native AI text/watermarks."},
    "motion_template": {"type": "string", "enum": list(SUPPORTED_TEMPLATES), "description": "Required when kind='motion_card'."},
    "motion_payload": {**_OBJ, "description": "Template data object (title/steps/takeaway, specs, prices, etc.)."},
}, required=["shot_id", "title", "kind"])

_CHAPTER_ITEM_SCHEMA = _schema({
    "chapter_id": {**_STR, "description": "Unique chapter ID (e.g. 'ch01')."},
    "title": {**_STR, "description": "Chapter title (also written as MP4 chapter bookmark)."},
    "shots": {"type": "array", "items": _SHOT_ITEM_SCHEMA, "minItems": 1},
}, required=["chapter_id", "title", "shots"])

_UI_META = {
    "pane": {"ui": {"resourceUri": UI_RESOURCE_URI, "visibility": ["model", "app"], "surfaces": ["aux_pane", "global"]}},
    "inline": {"ui": {"resourceUri": UI_RESOURCE_URI, "visibility": ["model", "app"], "surfaces": ["inline"]}},
    "app": {"ui": {"resourceUri": UI_RESOURCE_URI, "visibility": ["app"]}},
    None: None,
}

# Data-driven MCP tool registry: (name, meta_key, description, inputSchema)
_TOOL_SPECS: tuple[tuple[str, str | None, str, dict[str, Any]], ...] = (
    ("open_video_studio", "pane", "Open the 3-column Antigravity Video Studio workbench (aux_pane & global) with NLE filmstrip timeline, live monitor, 5D inspector, and asset vault. Tip: pass project_id to focus a specific project immediately.", _schema({"project_id": {**_STR, "description": "Optional project_id, slug, or directory path to focus."}})),
    ("avt_list_projects", None, "Discover and list recent video projects across ~/avt-projects and the studio index (slug, title, track, shot_count, total_cost, updated_at, project_dir).", _schema({"track": {"type": "string", "enum": ["education", "ecommerce", "game_cg"]}, "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20}})),
    ("avt_doctor", None, "Run a full-stack diagnostic check for FFmpeg/filters, CJK fonts, disk space, media_daemon, aitoken connectivity/balance, /colab-gpu availability, and orphaned .tmp files.", _schema({"test_connectivity": {**_BOOL, "default": True}, "auto_cleanup_tmp": {**_BOOL, "default": False}, "project_id": _STR})),
    ("avt_status", None, "Inspect dual-station auth status (CN CNY / Global USD), live balance & frozen quota, budget guardrails, FFmpeg readiness, recent projects, and active project summary.", _schema({"project_id": _STR})),
    ("avt_login", "inline", "Open the secure login & API Key card (loopback browser auth or private 0600 key input) for cn.aitoken.tools / aitoken.tools. Guardrail: NEVER ask the user to paste raw API keys into chat.", _schema({"station": _STATIONS_ENUM, "start_browser_auth": {**_BOOL, "default": True}})),
    ("avt_guardrails", None, "View or update financial safety guardrails (account minimum balance floor, default single-project spend cap, Chapter-1 pilot gate).", _schema({"min_balance_floor": {"type": "number", "minimum": 0}, "default_project_budget": {"type": "number", "minimum": 0.5}, "require_pilot_for_long_projects": _BOOL, "pilot_shot_threshold": {"type": "integer", "minimum": 2}})),
    ("avt_create_project", None, "Create or update a structured video project (Project -> Chapter[] -> Shot[]) combining AI video shots and $0.00 pure-code 60fps motion cards, automatically validating the storyboard and forecasting cost. Tip: pass auto_animatic=True to synthesize the $0 Animatic in 1 call.", _schema({
        "title": _STR, "slug": _STR, "track": {"type": "string", "enum": ["education", "ecommerce", "game_cg"], "default": "education"},
        "aspect_ratio": _AR_ENUM, "resolution": {**_RES_ENUM, "default": "1080p"}, "budget_limit": {"type": "number", "minimum": 0.5},
        "auto_animatic": {**_BOOL, "default": False}, "animatic_resolution": _RES_ENUM,
        "chapters": {"type": "array", "items": _CHAPTER_ITEM_SCHEMA, "minItems": 1},
        "anchors": {"type": "array", "items": _schema({"anchor_id": _STR, "name": _STR, "asset_type": {"type": "string", "enum": ["image", "audio", "video"], "default": "image"}, "local_path": _STR, "asset_id": _STR}, ["anchor_id", "name"])},
    }, ["title", "chapters"])),
    ("avt_validate_storyboard", None, "Run pre-flight validation BEFORE spending credits: checks shot durations, aspect alignment, reference_audio visual-input constraints, chaining order, and budget/pilot guardrails.", _schema({"project_id": _STR})),
    ("avt_prepare_anchor", None, "Register a local product/character image, video, or voice clip (with SHA256 dedup upload) OR generate a fresh character/first-frame image via /v1/images/generations adapted to project aspect ratio.", _schema({
        "project_id": _STR, "anchor_id": _STR, "name": _STR, "asset_type": {"type": "string", "enum": ["image", "audio", "video"], "default": "image"},
        "local_path": _STR, "generate_prompt": _STR, "image_model": {**_STR, "default": "seedream-5.5"},
        "crop_mode": {"type": "string", "enum": ["crop", "blur_pad", "none"], "default": "crop"}, "upload_to_cloud": {**_BOOL, "default": True},
    }, ["anchor_id", "name"])),
    ("avt_update_shot", None, "Patch 5D prompt fields, synced dialogue/subtitles, model/draft flags on a single shot, switch active Take, or reorder a shot without resending full project JSON.", _schema({"project_id": _STR, "shot_id": _STR, "updates": _OBJ, "select_take_number": {"type": "integer", "minimum": 1}, "move_direction": {"type": "string", "enum": ["up", "down"]}})),
    ("avt_render_motion_shot", None, "Render a $0.00 pure-code 60fps motion graphic clip locally via Pillow + FFmpeg.", _schema({"project_id": _STR, "shot_id": _STR, "template": {"type": "string", "enum": list(SUPPORTED_TEMPLATES)}, "payload": _OBJ, "duration": {"type": "number", "minimum": 1, "maximum": 30, "default": 4.0}, "aspect_ratio": _AR_ENUM, "resolution": {**_RES_ENUM, "default": "1080p"}, "output_path": _STR})),
    ("avt_preview_animatic", "inline", "Synthesize a $0.00 full-film Animatic rough-cut MP4 in seconds (storyboard cards, Ken Burns anchors, real motion cards, subtitles & optional BGM).", _schema({"project_id": _STR, "bgm_path": _STR, "bgm_volume": {"type": "number", "minimum": 0.02, "maximum": 0.6, "default": 0.14}, "fps": {"type": "integer", "enum": [24, 30], "default": 24}, "resolution": _RES_ENUM})),
    ("avt_run_shots", "inline", "Execute AI video generation and/or pure-code motion cards with checkpoint resume, 480p draft mode, force_reroll, dry_run simulation, and budget/pilot guardrails.", _schema({"project_id": _STR, "shot_ids": {"type": "array", "items": _STR}, "chapter_id": _STR, "pilot_only": {**_BOOL, "default": False}, "approve_pilot": {**_BOOL, "default": False}, "draft": _BOOL, "force_reroll": {**_BOOL, "default": False}, "dry_run": {**_BOOL, "default": False}, "concurrency": {"type": "integer", "minimum": 1, "maximum": 6, "default": 3}})),
    ("avt_cancel_run", None, "Cleanly cancel an in-flight batch generation run, releasing reserved budget, attempting upstream cancellation, and deleting partial .tmp files.", _schema({"project_id": _STR})),
    ("avt_upgrade_draft", "inline", "Losslessly upgrade an approved 480p Seedance 2.5 draft Take to 1080p using its original seed via draft_task_id.", _schema({"project_id": _STR, "shot_id": _STR, "target_resolution": {"type": "string", "enum": ["720p", "1080p"], "default": "1080p"}}, ["shot_id"])),
    ("avt_extract_frame", None, "Extract an HD cover image (cover.jpg) at a specific timestamp, OR extract a shot's final frame and bind it as the next shot's first_frame.", _schema({"project_id": _STR, "shot_id": _STR, "action": {"type": "string", "enum": ["cover", "chain_to_next"], "default": "cover"}, "timestamp": {"type": "number", "minimum": 0}}, ["shot_id"])),
    ("avt_compose_video", "inline", "Master the final video locally via FFmpeg: normalize clips, BGM ducking, EBU R128 loudnorm, paginated CJK subtitles, MP4 chapters, cover.jpg & multi-platform presets.", _schema({"project_id": _STR, "platform_preset": {"type": "string", "enum": list(PLATFORM_PRESETS.keys())}, "fps": {"type": "integer", "enum": [24, 25, 30, 60], "default": 30}, "bgm_path": _STR, "bgm_volume": {"type": "number", "minimum": 0.02, "maximum": 0.6, "default": 0.14}, "enable_loudnorm": {**_BOOL, "default": True}, "burn_subtitles": {**_BOOL, "default": True}, "export_chapter_packs": {**_BOOL, "default": True}})),
    ("avt_cost_ledger", None, "Inspect the itemized Cost Ledger for a project (timestamps, models, shots, 480p draft vs 1080p HD vs $0 renders, and total spend vs budget cap).", _schema({"project_id": _STR})),
    ("avt_colab_voice_script", None, "Generate a CosyVoice 2 / IndexTTS-2 zero-shot voice cloning batch script for /colab-gpu OR bind completed voice_result_manifest.json WAVs back onto project shots.", _schema({"project_id": _STR, "reference_audio_filename": {**_STR, "default": "teacher_voice_8s.wav"}, "reference_transcript": {**_STR, "default": ""}, "engine": {"type": "string", "enum": ["cosyvoice2", "indextts2"], "default": "cosyvoice2"}, "bind_manifest_path": _STR, "include_script_inline": {**_BOOL, "default": False}})),
    # APP_ONLY UI tools
    ("app_save_api_key", "app", "UI-only: Save user API key privately (0600, atomic).", _schema({"api_key": _STR, "station": _STATIONS_ENUM}, ["api_key"])),
    ("app_switch_station", "app", "UI-only: Switch active station between cn and global.", _schema({"station": _STATIONS_ENUM}, ["station"])),
    ("app_start_browser_auth", "app", "UI-only: Start temporary 127.0.0.1 loopback callback server.", _schema({"station": _STATIONS_ENUM})),
    ("app_poll_browser_auth", "app", "UI-only: Poll active loopback browser auth session.", _schema({"session_id": _STR}, ["session_id"])),
    ("app_logout", "app", "UI-only: Clear saved credentials for active or specified station.", _schema({"station": {"type": "string", "enum": ["cn", "global", "all"]}})),
    ("app_refresh_studio", "app", "UI-only: Fetch fresh studio snapshot.", _schema({"project_id": _STR, "fetch_remote": {**_BOOL, "default": True}})),
    ("app_run_doctor", "app", "UI-only: Run avt_doctor health diagnostics.", _schema({"test_connectivity": {**_BOOL, "default": True}, "auto_cleanup_tmp": {**_BOOL, "default": False}, "project_id": _STR})),
    ("app_test_connectivity", "app", "UI-only: Ping active aitoken station.", _schema({"station": _STATIONS_ENUM})),
    ("app_reroll_shot", "app", "UI-only: Reroll a single shot preserving takes history.", _schema({"project_id": _STR, "shot_id": _STR, "updates": _OBJ, "draft": _BOOL}, ["shot_id"])),
    ("app_upgrade_draft_shot", "app", "UI-only: Upgrade a 480p draft shot take to 1080p.", _schema({"project_id": _STR, "shot_id": _STR, "target_resolution": {**_STR, "default": "1080p"}}, ["shot_id"])),
    ("app_compose_project", "app", "UI-only: Compose and export deliverable packages.", _schema({"project_id": _STR, "platform_preset": _STR, "burn_subtitles": {**_BOOL, "default": True}, "export_chapter_packs": {**_BOOL, "default": True}})),
    ("app_preview_animatic", "app", "UI-only: Synthesize $0.00 Animatic preview MP4.", _schema({"project_id": _STR, "resolution": {**_STR, "default": "720p"}})),
    ("app_cancel_run", "app", "UI-only: Cancel any in-flight batch generation.", _schema({"project_id": _STR})),
    ("app_update_guardrails", "app", "UI-only: Persist updated budget guardrails.", _schema({"min_balance_floor": _NUM, "default_project_budget": _NUM, "require_pilot_for_long_projects": _BOOL, "pilot_shot_threshold": _INT})),
    ("app_update_shot", "app", "UI-only: Save 5D structured prompt or synced dialogue edits.", _schema({"project_id": _STR, "shot_id": _STR, "updates": _OBJ}, ["shot_id", "updates"])),
    ("app_select_take", "app", "UI-only: Switch the active Take of a shot.", _schema({"project_id": _STR, "shot_id": _STR, "take_number": _INT}, ["shot_id", "take_number"])),
    ("app_toggle_take_star", "app", "UI-only: Toggle star-lock on a Take.", _schema({"project_id": _STR, "shot_id": _STR, "take_number": _INT}, ["shot_id", "take_number"])),
    ("app_reorder_shots", "app", "UI-only: Drag-reorder or move a shot up/down.", _schema({"project_id": _STR, "chapter_id": _STR, "ordered_shot_ids": {"type": "array", "items": _STR}, "move_shot_id": _STR, "direction": {"type": "string", "enum": ["up", "down"]}})),
    ("app_chain_last_frame", "app", "UI-only: Extract tail frame and chain to next shot.", _schema({"project_id": _STR, "shot_id": _STR}, ["shot_id"])),
    ("app_extract_cover", "app", "UI-only: Extract an HD cover.jpg frame from a shot.", _schema({"project_id": _STR, "shot_id": _STR, "timestamp": _NUM}, ["shot_id"])),
    ("app_validate_storyboard", "app", "UI-only: Run pre-flight storyboard validation.", _schema({"project_id": _STR})),
    ("app_select_project", "app", "UI-only: Load an existing project or bootstrap from a starter template.", _schema({"project_id": _STR, "template_id": _STR})),
    ("app_bind_uploaded_anchor", "app", "UI-only: Register locally uploaded file into project anchors.", _schema({"project_id": _STR, "local_path": _STR, "name": _STR, "asset_type": {**_STR, "default": "image"}, "crop_mode": {**_STR, "default": "crop"}, "sync_cloud": {**_BOOL, "default": False}}, ["local_path", "name"])),
)


def _require_regular_file(raw_path: Any, label: str) -> Path:
    s = str(raw_path or "")
    if not s or "\x00" in s:
        raise ValueError(f"{label} 路径无效。")
    p = Path(s).resolve()
    if not p.exists():
        raise FileNotFoundError(f"{label} not found: {p}")
    if not p.is_file():
        raise ValueError(f"{label} 必须是已存在的普通文件（拒绝目录或特殊设备文件）: {p}")
    return p


def _json_result(data: Any) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(redact_obj(data), indent=2, ensure_ascii=False))]


def _recommend_next_step_from_validation(validation: dict[str, Any], project_id: str, *, animatic_ready: bool = False) -> str:
    if blockers := (validation.get("blocking_errors") or []):
        first = blockers[0]
        return f"Fix blocking error '{first.get('code')}' on {first.get('shot_id') or 'project'} via avt_update_shot or avt_prepare_anchor before running paid shots."
    pilot_arg = ", pilot_only=True" if (validation.get("cost_estimate") or {}).get("recommend_pilot_first") else ""
    if not animatic_ready:
        return f"Run avt_preview_animatic(project_id='{project_id}') for $0 pacing review or open_video_studio(project_id='{project_id}'), then run avt_run_shots(project_id='{project_id}', draft=True{pilot_arg})."
    return f"Open open_video_studio(project_id='{project_id}') to review the $0 Animatic, then run avt_run_shots(project_id='{project_id}', draft=True{pilot_arg})."


def _summarize_project_compact(project: dict[str, Any]) -> dict[str, Any]:
    chapters_brief = []
    total_shots = done_shots = 0
    for ch in project.get("chapters") or []:
        ch_shots = ch.get("shots") or []
        total_shots += len(ch_shots)
        done_shots += sum(1 for s in ch_shots if s.get("status") == "succeeded")
        chapters_brief.append({
            "chapter_id": ch["chapter_id"], "title": ch["title"],
            "shots": [
                {
                    "shot_id": s["shot_id"], "index": s.get("index"), "title": s.get("title"),
                    "kind": s.get("kind"), "duration": s.get("duration"), "status": s.get("status"),
                    "takes_count": len(s.get("takes") or []),
                    "active_take": (
                        s["takes"][s["active_take_index"]].get("take_number")
                        if s.get("takes") and 0 <= int(s.get("active_take_index", -1)) < len(s["takes"])
                        else None
                    ),
                }
                for s in ch_shots
            ],
        })
    return {
        "project_id": project["project_id"], "title": project["title"], "track": project.get("track"),
        "aspect_ratio": project.get("aspect_ratio"), "resolution": project.get("resolution"),
        "budget_limit": project.get("budget_limit"), "charged_amount": project.get("charged_amount", 0.0),
        "reserved_amount": project.get("reserved_amount", 0.0), "pilot_approved": bool(project.get("pilot_approved", False)),
        "anchors_count": len(project.get("anchors") or []), "total_shots": total_shots,
        "succeeded_shots": done_shots, "chapters": chapters_brief,
    }


def _clone_json_obj(obj: Any) -> Any:
    t = type(obj)
    if t is dict:
        return {k: _clone_json_obj(v) for k, v in obj.items()}
    if t is list:
        return [_clone_json_obj(v) for v in obj]
    return obj


class AVTStudioApp:
    """Stateful application container wiring AuthStore, AiTokenClient, BudgetGuard, ProjectManager & MediaDaemon."""

    def __init__(
        self, *, data_dir: Path, ui_html_path: Path | None = None, projects_root: Path | None = None,
        client: AiTokenClient | None = None, start_media_daemon: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.ui_html_path = Path(ui_html_path) if ui_html_path else (Path(__file__).resolve().parent.parent / "ui" / "dist" / "app.html")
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
        ffmpeg, ffprobe, version, filters = shutil.which("ffmpeg"), shutil.which("ffprobe"), None, {}
        try:
            ffmpeg, ffprobe = resolve_ffmpeg_bin("ffmpeg"), resolve_ffmpeg_bin("ffprobe")
            available = True
            vp = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=3)
            if vp.returncode == 0 and vp.stdout:
                version = vp.stdout.splitlines()[0].strip()
            fp = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=4)
            if fp.returncode == 0:
                filters = {fn: f" {fn} " in fp.stdout for fn in ("loudnorm", "sidechaincompress", "ass", "overlay")}
        except Exception:
            available = False
        return {"available": available, "ffmpeg_path": ffmpeg, "ffprobe_path": ffprobe, "version": version, "filters": filters}

    async def _try_avail_balance(self, authenticated: bool) -> float | None:
        if not authenticated:
            return None
        try:
            return (await self.client.get_quota())["available_balance"]
        except Exception:
            return None

    async def run_doctor(self, *, test_connectivity: bool = True, auto_cleanup_tmp: bool = False, project_id: str | None = None) -> dict[str, Any]:
        def _chk(cid: str, name: str, status: str, detail: str, hint: str = "") -> dict[str, str]:
            return {"id": cid, "name": name, "status": status, "detail": detail, "fix_hint": hint}

        checks: list[dict[str, Any]] = [
            _chk("runtime", "Python & Pillow 渲染引擎", "pass", f"Python {platform.python_version()} · Pillow {PIL.__version__} ({platform.system()} {platform.machine()})"),
        ]
        ff = self.check_ffmpeg_status()
        if ff["available"]:
            missing = [k for k, v in (ff.get("filters") or {}).items() if not v]
            only_ass = missing == ["ass"]
            checks.append(_chk(
                "ffmpeg", "FFmpeg / FFprobe 母带管线", "pass" if not missing or only_ass else "warn",
                f"{ff.get('version') or ff['ffmpeg_path']}" + (" (无 libass，自动启用 Pillow PNG 字幕渲染回退)" if only_ass else ""),
                "" if not missing else f"缺失滤镜: {', '.join(missing)}，可重装完整版 ffmpeg。",
            ))
        else:
            checks.append(_chk("ffmpeg", "FFmpeg / FFprobe 母带管线", "fail", "未检测到 ffmpeg 或 ffprobe 可执行文件。", "请先安装 FFmpeg：macOS 执行 `brew install ffmpeg`，Ubuntu/Debian 执行 `sudo apt install ffmpeg`。"))

        finfo = detect_cjk_font_info()
        checks.append(_chk("cjk_font", "中文字体探测（板书 & 字幕）", "pass" if finfo["cjk_ready"] else "warn", f"{finfo['family']} ({finfo['path'] or '内置回退字体'})", "" if finfo["cjk_ready"] else "建议安装 Noto Sans CJK 或通过环境变量 AVT_CJK_FONT 指定中文字体路径。"))

        check_dir = self.projects.default_projects_root
        check_dir.mkdir(parents=True, exist_ok=True)
        free_gb = round(shutil.disk_usage(check_dir).free / (1024**3), 2)
        d_st = "pass" if free_gb >= 2.0 else ("warn" if free_gb >= 0.3 else "fail")
        checks.append(_chk("disk_space", "本地工程磁盘剩余空间", d_st, f"{free_gb:.2f} GB 可用 ({check_dir})", "" if d_st == "pass" else "高清视频与多章节工程建议保留至少 2 GB 可用磁盘空间。"))

        d_ok = self.media_daemon.port > 0
        checks.append(_chk("media_daemon", "127.0.0.1 流媒体与直传守护", "pass" if d_ok else "warn", f"{self.media_daemon.origin} (HTTP 206 Range + 随机会话令牌)" if d_ok else "未启动（Headless 模式）", "" if d_ok else "重启 avt MCP 服务以启用本地流媒体预览与拖拽上传。"))

        auth_st = self.auth_store.get_public_status()
        if not auth_st["authenticated"]:
            checks.append(_chk("aitoken_auth", "aitoken 双站密钥与连通性", "warn", f"当前站点 {auth_st['station_short']} 未配置 API Key（仍可免费使用纯代码动效卡与 $0 Animatic 预演）", "调用 avt_login 或在工作台右上角配置 sk-cn-...（国内站）或 sk-...（国际站）API Key。"))
        else:
            det = detect_station_from_key(self.auth_store.get_api_key() or "")
            rnote = f" [警告：密钥前缀归属 {det}，当前激活站点为 {auth_st['station']}]" if det != auth_st["station"] else ""
            if test_connectivity:
                try:
                    ping = await self.client.test_connectivity()
                    checks.append(_chk("aitoken_auth", "aitoken 双站密钥与连通性", "warn" if rnote else "pass", f"{auth_st['station_short']} ({auth_st['key_masked']}) · 延迟 {ping['latency_ms']}ms · 余额 {auth_st['currency_symbol']}{ping['available_balance']:.2f} · 模型 {ping['models_count']} 个{rnote}", "检查站点切换是否与 Key 前缀一致。" if rnote else ""))
                except Exception as exc:
                    checks.append(_chk("aitoken_auth", "aitoken 双站密钥与连通性", "fail", f"{auth_st['station_short']} 连通性测试失败：{redact_text(str(exc))}", "检查网络连接、API Key 是否过期或站点是否匹配（sk-cn- 走国内站，sk- 走国际站）。"))
            else:
                checks.append(_chk("aitoken_auth", "aitoken 双站密钥与路由", "warn" if rnote else "pass", f"{auth_st['station_short']} ({auth_st['key_masked']}) -> {auth_st['api_base']}{rnote}", "可传入 test_connectivity=true 进行真实余额与延迟探测。" if not rnote else "建议切换至与 Key 前缀匹配的站点。"))

        colab_ok = (Path.home() / ".gemini" / "config" / "plugins" / "colab-gpu").exists()
        checks.append(_chk("colab_gpu", "/colab-gpu 零样本语音克隆联动", "pass", "已检测到 colab-gpu 插件（支持 CosyVoice 2 / IndexTTS-2 专属音色克隆）" if colab_ok else "未检测到 colab-gpu 插件（可选；默认 Seedance 原生有声即可零门槛出片）", "" if colab_ok else "如需克隆本人/老师专属音色，可安装 colab-gpu 插件。"))

        stale_targets = [self.data_dir]
        try:
            stale_targets.append(self.projects.load_project(project_id)[1])
        except FileNotFoundError:
            pass
        if auto_cleanup_tmp:
            cleaned = sum(len(cleanup_stale_tmp_files(d)) for d in stale_targets)
            checks.append(_chk("temp_hygiene", "残留临时文件清理", "pass", f"已自动清理 {cleaned} 个残留 .tmp 临时文件。"))
        else:
            sc = sum(1 for d in stale_targets if d.exists() for p in d.rglob("*") if (p.is_file() and (p.name.endswith(".tmp") or ".tmp." in p.name)) or (p.is_dir() and p.name == "_sub_pngs"))
            checks.append(_chk("temp_hygiene", "残留临时文件检查", "pass" if sc == 0 else "warn", "无中断残留 .tmp 垃圾文件" if sc == 0 else f"发现 {sc} 个中断残留临时文件", "" if sc == 0 else "调用 avt_doctor(auto_cleanup_tmp=true) 一键安全清理。"))

        passed = sum(1 for c in checks if c["status"] == "pass")
        warnings = sum(1 for c in checks if c["status"] == "warn")
        failed = sum(1 for c in checks if c["status"] == "fail")
        icons = {"pass": "✓", "warn": "⚠", "fail": "✕"}
        return redact_obj({
            "ok": True, "overall_status": "action_required" if failed else ("degraded" if warnings else "healthy"),
            "passed": passed, "warnings": warnings, "failed": failed,
            "summary_lines": [f"{icons[c['status']]} {c['name']}: {c['detail']}" for c in checks], "checks": checks,
        })

    def _enrich_project_urls(self, project: dict[str, Any], project_dir: Path) -> dict[str, Any]:
        self.media_daemon.register_root(project_dir)
        enriched = _clone_json_obj(project)
        enriched["project_dir"] = str(project_dir)
        anchors_by_id = {a["anchor_id"]: a for a in enriched.get("anchors") or []}
        url_cache: dict[str, str | None] = {}

        def _url(p_str: str | None) -> str | None:
            if not p_str:
                return None
            if p_str not in url_cache:
                url_cache[p_str] = self.media_daemon.media_url_for(p_str) if os.path.exists(p_str) else None
            return url_cache[p_str]

        for anc in enriched.get("anchors") or []:
            if u := _url(anc.get("local_path")):
                anc["media_url"] = u
        for ch in enriched.get("chapters") or []:
            for sh in ch.get("shots") or []:
                sh["compiled_prompt"] = compile_shot_prompt(sh, anchors_by_id)
                for tk in sh.get("takes") or []:
                    if u := _url(tk.get("local_video_path")):
                        tk["media_url"] = u
                    if lf_u := _url(tk.get("local_last_frame_path")):
                        tk["last_frame_media_url"] = lf_u
        deliv = enriched.get("deliverables") or {}
        for key in ("subtitled_mp4", "clean_mp4", "srt_path", "vtt_path", "ass_path", "cover_jpg", "animatic_mp4"):
            if u := _url(deliv.get(key)):
                deliv[f"{key}_url"] = u
        for item in deliv.get("chapter_pack") or []:
            if u := _url(item.get("path")):
                item["media_url"] = u
        return enriched

    async def get_studio_snapshot(self, project_id_or_dir: str | None = None, *, fetch_remote: bool = True) -> dict[str, Any]:
        auth_st = self.auth_store.get_public_status()
        quota, models, remote_err = None, [], None
        if fetch_remote and auth_st["authenticated"]:
            try:
                quota = await self.client.get_quota()
            except Exception as exc:
                remote_err = redact_text(str(exc))
            try:
                models = await self.client.list_models()
            except Exception as exc:
                remote_err = remote_err or redact_text(str(exc))

        active_proj = cost_est = validation = ledger = None
        try:
            proj, pdir = self.projects.load_project(project_id_or_dir)
            active_proj = self._enrich_project_urls(proj, pdir)
            cost_est = self.budget_guard.estimate_project_cost(proj, currency=auth_st["currency"], models_catalog=models or None)
            validation = validate_storyboard(proj, budget_guard=self.budget_guard, currency=auth_st["currency"], available_balance=quota["available_balance"] if quota else None, models_catalog=models or None)
            ledger = summarize_cost_ledger(proj, currency=auth_st["currency"])
        except FileNotFoundError:
            pass

        ip_items = [
            {**it, **({"media_url": self.media_daemon.media_url_for(it["local_path"])} if it.get("local_path") and os.path.exists(it["local_path"]) else {})}
            for it in self.media_daemon.ip_library.list_items()
        ]
        return redact_obj({
            "auth": auth_st, "quota": quota, "remote_error": remote_err, "models": models,
            "guardrails": self.budget_guard.get_config().to_dict(), "ffmpeg": self.check_ffmpeg_status(),
            "media_daemon": {"origin": self.media_daemon.origin, "base_url": self.media_daemon.base_url},
            "active_project": active_proj, "cost_estimate": cost_est, "validation": validation, "cost_ledger": ledger,
            "platform_presets": list(PLATFORM_PRESETS.values()), "recent_projects": self.projects.list_projects(),
            "ip_library": ip_items, "starter_templates": STARTER_TEMPLATES,
        })

    def get_ui_resource_meta(self) -> dict[str, Any]:
        return {"ui": {"csp": {"connectDomains": [self.media_daemon.origin], "resourceDomains": [self.media_daemon.origin]}}}

    def read_ui_html(self) -> str:
        if self.ui_html_path.exists():
            return self.ui_html_path.read_text(encoding="utf-8")
        return "<!doctype html><html><body style='background:#0b0d13;color:#f4f4f5;font-family:sans-serif;padding:24px'><h2>Antigravity Video Studio UI Not Built</h2><p>Run <code>cd ui &amp;&amp; npm install &amp;&amp; npm run build</code>.</p></body></html>"

    def build_tool_list(self) -> list[types.Tool]:
        return [
            types.Tool.model_validate({"name": name, "description": desc, "inputSchema": schema, **({"_meta": _UI_META[mk]} if mk else {})})
            for name, mk, desc, schema in _TOOL_SPECS
        ]

    async def _run_animatic(self, proj: dict[str, Any], pdir: Path, *, currency: str, resolution: str, fps: int = 24, bgm_path: Path | None = None, bgm_volume: float = 0.14) -> dict[str, Any]:
        anim = await asyncio.to_thread(compose_animatic_preview, project=proj, project_dir=pdir, bgm_path=bgm_path, bgm_volume=bgm_volume, fps=fps, resolution=resolution)
        proj.setdefault("deliverables", {})["animatic_mp4"] = anim["animatic_mp4"]
        append_ledger_entry(proj, operation="animatic_dry_run", model="code:animatic_card", amount=0.0, currency=currency, resolution=resolution, simulated=True, note=f"$0 免费预演片合成（共 {anim['shots_rendered']} 镜，{anim['duration']}s）")
        self.projects.save_project(proj, pdir)
        for k in ("animatic_mp4", "srt_path", "vtt_path"):
            anim[f"{k}_url"] = self.media_daemon.media_url_for(anim[k])
        return anim

    async def handle_tool_call(self, name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
        args = dict(arguments or {})
        try:
            if name == "open_video_studio":
                return _json_result({"ok": True, "view": "studio", "snapshot": await self.get_studio_snapshot(args.get("project_id"), fetch_remote=True)})
            if name == "avt_list_projects":
                projects = self.projects.list_projects(scan_disk=True, track=args.get("track"), limit=int(args.get("limit") or 20))
                nxt = f"Resume a project by passing project_id='{projects[0]['project_id']}' to avt_status, open_video_studio, avt_update_shot, or avt_run_shots." if projects else "No existing projects found. Call avt_create_project to start a new video project."
                return _json_result({"ok": True, "count": len(projects), "projects_root": str(self.projects.default_projects_root.resolve()), "projects": projects, "recommended_next_step": nxt})
            if name in ("avt_doctor", "app_run_doctor"):
                return _json_result(await self.run_doctor(test_connectivity=bool(args.get("test_connectivity", True)), auto_cleanup_tmp=bool(args.get("auto_cleanup_tmp", False)), project_id=args.get("project_id")))
            if name == "app_test_connectivity":
                return _json_result(await self.client.test_connectivity(station=args.get("station")))
            if name == "avt_status":
                snap = await self.get_studio_snapshot(args.get("project_id"), fetch_remote=True)
                return _json_result({
                    "ok": True, "auth": snap["auth"], "quota": snap["quota"], "remote_error": snap["remote_error"],
                    "guardrails": snap["guardrails"], "ffmpeg": snap["ffmpeg"], "recent_projects": snap["recent_projects"],
                    "active_project_summary": _summarize_project_compact(snap["active_project"]) if snap["active_project"] else None,
                })
            if name == "avt_login":
                st = args.get("station") or self.auth_store.get_active_station()
                sess = self.browser_auth.start_session(station=st) if args.get("start_browser_auth", True) else None
                return _json_result({"ok": True, "view": "login", "auth": self.auth_store.get_public_status(), "browser_session": sess, "note": "请在 Antigravity Video Studio 面板内完成一键网页授权或私密粘贴 API Key，切勿在聊天框中发送明文密钥。"})
            if name in ("avt_guardrails", "app_update_guardrails"):
                kwargs = {"currency": self.auth_store.get_public_status()["currency"], **{k: args[k] for k in ("min_balance_floor", "default_project_budget", "require_pilot_for_long_projects", "pilot_shot_threshold") if k in args}}
                cfg = self.budget_guard.update_config(**kwargs) if len(kwargs) > 1 else self.budget_guard.get_config()
                return _json_result({"ok": True, "guardrails": cfg.to_dict()})
            if name == "avt_create_project":
                if not args.get("title") or not args.get("chapters"):
                    raise AVTError("INVALID_PARAMETER", "avt_create_project requires non-empty 'title' and 'chapters'.", fix_hint="Provide title (string) and chapters (non-empty array).", next_action="Retry avt_create_project with valid title and at least one chapter & shot.")
                proj, pdir = self.projects.create_or_update_project(
                    title=str(args["title"]), slug=args.get("slug"), track=str(args.get("track") or "education"),
                    aspect_ratio=str(args.get("aspect_ratio") or "16:9"), resolution=str(args.get("resolution") or "1080p"),
                    budget_limit=args.get("budget_limit"), chapters=args.get("chapters"), anchors=args.get("anchors"),
                )
                self.media_daemon.register_root(pdir)
                auth_st = self.auth_store.get_public_status()
                val = validate_storyboard(proj, budget_guard=self.budget_guard, currency=auth_st["currency"])
                anim = await self._run_animatic(proj, pdir, currency=auth_st["currency"], resolution=str(args.get("animatic_resolution") or "720p")) if (bool(args.get("auto_animatic", False)) and val["valid"]) else None
                resp = {
                    "ok": True, "project_id": proj["project_id"], "project_dir": str(pdir), "cost_estimate": val["cost_estimate"],
                    "validation": {k: val[k] for k in ("valid", "blocking_errors", "warnings", "summary")},
                    "project_summary": _summarize_project_compact(proj),
                    "recommended_next_step": _recommend_next_step_from_validation(val, proj["project_id"], animatic_ready=anim is not None),
                    **({"animatic": anim} if anim is not None else {}),
                }
                return _json_result(resp)
            if name in ("avt_validate_storyboard", "app_validate_storyboard"):
                proj, _ = self.projects.load_project(args.get("project_id"))
                auth_st = self.auth_store.get_public_status()
                val = validate_storyboard(proj, budget_guard=self.budget_guard, currency=auth_st["currency"], available_balance=await self._try_avail_balance(auth_st["authenticated"]))
                return _json_result({"ok": True, "project_id": proj["project_id"], "validation": val, "recommended_next_step": _recommend_next_step_from_validation(val, proj["project_id"])})
            if name == "avt_prepare_anchor":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                aid, atype, cmode = str(args["anchor_id"]), str(args.get("asset_type") or "image"), str(args.get("crop_mode") or "crop")
                assets_dir = pdir / "assets"
                assets_dir.mkdir(parents=True, exist_ok=True)
                auth_st, gen_meta = self.auth_store.get_public_status(), None
                if args.get("local_path"):
                    src = _require_regular_file(args["local_path"], "Anchor source file")
                    local_path = assets_dir / src.name
                    if src != local_path:
                        atomic_copy_file(src, local_path)
                elif args.get("generate_prompt"):
                    sz = {"16:9": "1920x1080", "9:16": "1080x1920", "21:9": "2520x1080", "1:1": "1024x1024"}.get(str(proj.get("aspect_ratio") or "16:9"), "1920x1080")
                    local_path = assets_dir / f"{aid}_generated.png"
                    gen_meta = await self.client.generate_image(prompt=str(args["generate_prompt"]), output_path=local_path, model=str(args.get("image_model") or "seedream-5.5"), size=sz)
                    append_ledger_entry(proj, operation="image_anchor", model=str(args.get("image_model") or "seedream-5.5"), amount=float(gen_meta.get("charged_amount") or 0.0), currency=auth_st["currency"], resolution=sz, note=f"定妆图/首帧锚点生成: {aid}")
                    self.projects.save_project(proj, pdir)
                else:
                    raise ValueError("请提供 local_path（本地已有素材）或 generate_prompt（生成定妆图）。")
                if atype == "image" and cmode in ("crop", "blur_pad"):
                    local_path = crop_image_for_aspect(local_path, str(proj.get("aspect_ratio") or "16:9"), mode=cmode, output_path=assets_dir / f"{aid}_adapted.png")
                cloud = await self.client.upload_and_register_asset(local_path, asset_type=atype) if (args.get("upload_to_cloud", True) and self.auth_store.get_api_key()) else {}
                anchor = {
                    "anchor_id": aid, "name": str(args["name"]), "asset_type": atype, "local_path": str(local_path.resolve()),
                    "sha256": cloud.get("sha256") or compute_file_sha256(local_path), "asset_id": cloud.get("asset_id"),
                    "reused_from_cache": cloud.get("reused_from_cache", False), "crop_mode": cmode,
                    "aspect_ratio": proj.get("aspect_ratio", "16:9"), "status": "available" if cloud.get("asset_id") else "local_ready",
                }
                self.projects.add_or_update_anchor(str(pdir), anchor)
                anchor["media_url"] = self.media_daemon.media_url_for(local_path)
                return _json_result({"ok": True, "anchor": anchor, "generated": gen_meta})
            if name == "avt_update_shot":
                pid, sid, updated = args.get("project_id"), args.get("shot_id"), None
                if args.get("updates") and sid:
                    updated = self.projects.update_shot_5d(pid, str(sid), dict(args["updates"]))
                if args.get("select_take_number") is not None and sid:
                    updated = self.projects.select_take(pid, str(sid), int(args["select_take_number"]))
                if args.get("move_direction") and sid:
                    self.projects.reorder_shots(pid, move_shot_id=str(sid), direction=str(args["move_direction"]))
                proj, _ = self.projects.load_project(pid)
                if updated is None and sid:
                    _, updated, _ = self.projects.find_shot(proj, str(sid))
                return _json_result({"ok": True, "shot": updated, "project_summary": _summarize_project_compact(proj)})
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
                    res = await self.projects.execute_single_shot(project=proj, project_dir=pdir, shot=shot, previous_shot=None, client=None, budget_guard=self.budget_guard, force_reroll=True)
                    if (tk := res.get("take") or {}).get("local_video_path"):
                        tk["media_url"] = self.media_daemon.media_url_for(tk["local_video_path"])
                    return _json_result({"ok": True, "result": res})
                raw_out = args.get("output_path")
                if raw_out:
                    raw_s = str(raw_out)
                    out_p = Path(raw_s).resolve()
                    if ".." in Path(raw_s).parts or "\x00" in raw_s or not self.media_daemon._is_path_allowed(out_p, raw_input=raw_s):
                        raise AVTError("PATH_NOT_ALLOWED", "output_path 必须位于受控工程目录或插件数据目录内，拒绝写入任意系统路径。", fix_hint="省略 output_path 使用默认目录，或指定当前工程目录下的 .mp4 路径。", next_action="重试 avt_render_motion_shot 并传入工程目录内的路径。", status_code=403)
                else:
                    out_p = self.data_dir / "motion_preview.mp4"
                res = await asyncio.to_thread(render_motion_card, template=str(args.get("template") or "formula_steps"), payload=dict(args.get("payload") or {}), output_path=out_p, duration=float(args.get("duration") or 4.0), aspect_ratio=str(args.get("aspect_ratio") or "16:9"), resolution=str(args.get("resolution") or "1080p"), fps=60)
                res["media_url"] = self.media_daemon.media_url_for(out_p)
                return _json_result({"ok": True, "render": res})
            if name in ("avt_preview_animatic", "app_preview_animatic"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                bgm = _require_regular_file(args["bgm_path"], "BGM file") if args.get("bgm_path") else None
                anim = await self._run_animatic(proj, pdir, currency=self.auth_store.get_public_status()["currency"], resolution=str(args.get("resolution") or "720p"), fps=int(args.get("fps") or 24), bgm_path=bgm, bgm_volume=float(args.get("bgm_volume") or 0.14))
                out: dict[str, Any] = {"ok": True, "animatic": anim, "recommended_next_step": f"Call open_video_studio(project_id='{proj['project_id']}') so the user can review the $0 Animatic, then run avt_run_shots(project_id='{proj['project_id']}', draft=True) once timing is approved."}
                out["project" if name == "app_preview_animatic" else "project_summary"] = self._enrich_project_urls(proj, pdir) if name == "app_preview_animatic" else _summarize_project_compact(proj)
                return _json_result(out)
            if name == "avt_run_shots":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                if args.get("approve_pilot"):
                    proj["pilot_approved"] = True
                    self.projects.save_project(proj, pdir)
                auth_st = self.auth_store.get_public_status()
                avail_bal = await self._try_avail_balance(auth_st["authenticated"] and not args.get("dry_run"))
                run_res = await self.projects.run_shots(
                    project_id_or_dir=str(pdir), client=self.client if auth_st["authenticated"] else None,
                    budget_guard=self.budget_guard, shot_ids=args.get("shot_ids"), chapter_id=args.get("chapter_id"),
                    pilot_only=bool(args.get("pilot_only", False)), override_draft=args.get("draft"),
                    force_reroll=bool(args.get("force_reroll", False)), dry_run=bool(args.get("dry_run", False)),
                    concurrency=int(args.get("concurrency") or 3), currency=auth_st["currency"], available_balance=avail_bal,
                )
                proj, pdir = self.projects.load_project(str(pdir))
                summary = _summarize_project_compact(proj)
                has_drafts = any(s["takes"][s["active_take_index"]].get("is_draft") for ch in proj.get("chapters") or [] for s in ch.get("shots") or [] if s.get("takes") and 0 <= int(s.get("active_take_index", -1)) < len(s["takes"]))
                paused_reason = next((r.get("reason") for r in run_res.get("results") or [] if r.get("status") == "paused_budget" and r.get("reason")), None)
                if run_res.get("paused_budget") or paused_reason:
                    nxt = f"Run paused ({paused_reason or 'budget_guardrail'}). Check avt_status / avt_guardrails or confirm pilot before resuming."
                elif has_drafts:
                    nxt = f"Open open_video_studio(project_id='{proj['project_id']}') to review 480p drafts, then call avt_upgrade_draft(project_id='{proj['project_id']}', shot_id=...) on winning Takes before avt_compose_video."
                elif summary["total_shots"] > 0 and summary["succeeded_shots"] == summary["total_shots"]:
                    nxt = f"All shots succeeded. Call avt_compose_video(project_id='{proj['project_id']}') to master final MP4/SRT/VTT deliverables."
                else:
                    nxt = f"Inspect remaining pending/failed shots and resume via avt_run_shots(project_id='{proj['project_id']}')."
                return _json_result({"ok": True, "run": run_res, "project_summary": summary, "recommended_next_step": nxt, "project": self._enrich_project_urls(proj, pdir)})
            if name in ("avt_cancel_run", "app_cancel_run"):
                res = await self.projects.cancel_project_run(args.get("project_id"), client=self.client if self.auth_store.get_api_key() else None)
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "cancelled": res, **({"project": self._enrich_project_urls(proj, pdir)} if name == "app_cancel_run" else {})})
            if name in ("avt_upgrade_draft", "app_upgrade_draft_shot"):
                auth_st = self.auth_store.get_public_status()
                res = await self.projects.upgrade_draft_shot(project_id_or_dir=args.get("project_id"), shot_id=str(args["shot_id"]), client=self.client, budget_guard=self.budget_guard, target_resolution=str(args.get("target_resolution") or "1080p"), currency=auth_st["currency"], available_balance=await self._try_avail_balance(auth_st["authenticated"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "upgrade": res, "project": self._enrich_project_urls(proj, pdir)})
            if name in ("avt_extract_frame", "app_extract_cover", "app_chain_last_frame"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                sid = str(args["shot_id"])
                if name == "app_chain_last_frame" or args.get("action") == "chain_to_next":
                    chained = await asyncio.to_thread(self.projects.chain_last_frame_to_next, str(pdir), sid)
                    proj, pdir = self.projects.load_project(str(pdir))
                    chained["media_url"] = self.media_daemon.media_url_for(chained["last_frame_path"])
                    return _json_result({"ok": True, "chained": chained, "project": self._enrich_project_urls(proj, pdir)})
                _, shot, _ = self.projects.find_shot(proj, sid)
                takes, idx = shot.get("takes") or [], int(shot.get("active_take_index", len(shot.get("takes") or []) - 1))
                if not takes or not (0 <= idx < len(takes)) or not takes[idx].get("local_video_path"):
                    raise FileNotFoundError(f"镜头 {sid} 尚无本地成片，无法抽取高清封面帧。")
                cover_out = pdir / "exports" / f"{proj['slug']}_{sid}_cover.jpg"
                await asyncio.to_thread(extract_video_frame, Path(takes[idx]["local_video_path"]), cover_out, timestamp=args.get("timestamp"))
                proj.setdefault("deliverables", {})["cover_jpg"] = str(cover_out.resolve())
                self.projects.save_project(proj, pdir)
                return _json_result({"ok": True, "cover_jpg": str(cover_out.resolve()), "cover_jpg_url": self.media_daemon.media_url_for(cover_out), "project": self._enrich_project_urls(proj, pdir)})
            if name in ("avt_compose_video", "app_compose_project"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                bgm = _require_regular_file(args["bgm_path"], "BGM file") if args.get("bgm_path") else None
                deliv = await asyncio.to_thread(
                    compose_project_video, project=proj, project_dir=pdir, fps=int(args.get("fps") or 30),
                    bgm_path=bgm, bgm_volume=float(args.get("bgm_volume") or 0.14),
                    enable_loudnorm=bool(args.get("enable_loudnorm", True)), burn_subtitles=bool(args.get("burn_subtitles", True)),
                    export_chapter_packs=bool(args.get("export_chapter_packs", True)), platform_preset=args.get("platform_preset"),
                )
                if (prev_anim := (proj.get("deliverables") or {}).get("animatic_mp4")) and not deliv.get("animatic_mp4"):
                    deliv["animatic_mp4"] = prev_anim
                proj["deliverables"] = deliv
                self.projects.save_project(proj, pdir)
                enriched = self._enrich_project_urls(proj, pdir)
                return _json_result({
                    "ok": True, "project_id": proj["project_id"], "deliverables": enriched["deliverables"],
                    "project_summary": _summarize_project_compact(proj),
                    "recommended_next_step": f"Present exported file paths (subtitled_mp4, clean_mp4, srt_path, vtt_path, cover_jpg) and call open_video_studio(project_id='{proj['project_id']}') so the user can preview or save copies to Desktop.",
                    **({"project": enriched} if name == "app_compose_project" else {}),
                })
            if name == "avt_cost_ledger":
                proj, _ = self.projects.load_project(args.get("project_id"))
                return _json_result({"ok": True, "project_id": proj["project_id"], "cost_ledger": summarize_cost_ledger(proj, currency=self.auth_store.get_public_status()["currency"])})
            if name == "avt_colab_voice_script":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                if args.get("bind_manifest_path"):
                    bound = bind_voice_results_to_project(proj, Path(str(args["bind_manifest_path"])))
                    self.projects.save_project(proj, pdir)
                    return _json_result({"ok": True, "bound": bound, "project_summary": _summarize_project_compact(proj)})
                bundle = build_colab_voice_bundle(project=proj, reference_audio_filename=str(args.get("reference_audio_filename") or "teacher_voice_8s.wav"), reference_transcript=str(args.get("reference_transcript") or ""), engine=str(args.get("engine") or "cosyvoice2"), output_dir=pdir / "assets" / "colab_voice")
                if not args.get("include_script_inline", False):
                    bundle = {k: v for k, v in bundle.items() if k != "script"}
                return _json_result({"ok": True, "colab_voice": bundle})

            # --- APP_ONLY Handlers ---
            if name == "app_save_api_key":
                self.auth_store.save_api_key(str(args["api_key"]), station=args.get("station"))
                return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(fetch_remote=True)})
            if name == "app_switch_station":
                self.auth_store.switch_station(str(args["station"]))
                return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(fetch_remote=True)})
            if name == "app_start_browser_auth":
                return _json_result({"ok": True, "session": self.browser_auth.start_session(station=args.get("station"))})
            if name == "app_poll_browser_auth":
                polled = self.browser_auth.poll_session(str(args["session_id"]))
                return _json_result({"ok": True, "session": polled, "snapshot": await self.get_studio_snapshot(fetch_remote=(polled.get("status") == "completed"))})
            if name == "app_logout":
                self.auth_store.logout(args.get("station"))
                return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(fetch_remote=False)})
            if name == "app_refresh_studio":
                return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(args.get("project_id"), fetch_remote=bool(args.get("fetch_remote", True)))})
            if name in ("app_update_shot", "app_select_take", "app_toggle_take_star"):
                pid, sid = args.get("project_id"), str(args["shot_id"])
                shot = (
                    self.projects.update_shot_5d(pid, sid, dict(args["updates"])) if name == "app_update_shot"
                    else (self.projects.select_take(pid, sid, int(args["take_number"])) if name == "app_select_take" else self.projects.toggle_take_star(pid, sid, int(args["take_number"])))
                )
                proj, pdir = self.projects.load_project(pid)
                return _json_result({"ok": True, "shot": shot, "project": self._enrich_project_urls(proj, pdir)})
            if name == "app_reorder_shots":
                proj, pdir = self.projects.reorder_shots(args.get("project_id"), chapter_id=args.get("chapter_id"), ordered_shot_ids=args.get("ordered_shot_ids"), move_shot_id=args.get("move_shot_id"), direction=args.get("direction"))
                return _json_result({"ok": True, "project": self._enrich_project_urls(proj, pdir)})
            if name == "app_reroll_shot":
                if args.get("updates"):
                    self.projects.update_shot_5d(args.get("project_id"), str(args["shot_id"]), dict(args["updates"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                _, shot, _ = self.projects.find_shot(proj, str(args["shot_id"]))
                auth_st = self.auth_store.get_public_status()
                res = await self.projects.execute_single_shot(
                    project=proj, project_dir=pdir, shot=shot, previous_shot=self.projects.find_previous_shot(proj, str(args["shot_id"])),
                    client=self.client if auth_st["authenticated"] else None, budget_guard=self.budget_guard,
                    currency=auth_st["currency"], available_balance=await self._try_avail_balance(auth_st["authenticated"] and shot["kind"] == "ai_video"),
                    override_draft=args.get("draft"), is_pilot=True, force_reroll=True,
                )
                proj, pdir = self.projects.load_project(str(pdir))
                return _json_result({"ok": True, "reroll": res, "project": self._enrich_project_urls(proj, pdir)})
            if name == "app_select_project":
                if tid := args.get("template_id"):
                    tpl = next((t for t in STARTER_TEMPLATES if t["id"] == tid), None)
                    if not tpl:
                        raise ValueError(f"Unknown template_id: {tid}")
                    _, pdir = self.projects.create_or_update_project(title=tpl["title"], slug=tpl["id"], track=tpl["track"], aspect_ratio=tpl["aspect_ratio"], resolution=tpl["resolution"], budget_limit=tpl["budget_limit"], chapters=tpl["chapters"])
                    return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(str(pdir), fetch_remote=False)})
                return _json_result({"ok": True, "snapshot": await self.get_studio_snapshot(args.get("project_id"), fetch_remote=False)})
            if name == "app_bind_uploaded_anchor":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                self.media_daemon.register_root(pdir)
                raw_local = str(args["local_path"])
                src_p = Path(raw_local)
                if not self.media_daemon._is_path_allowed(src_p, raw_input=raw_local):
                    raise AVTError("PATH_NOT_ALLOWED", "拒绝绑定受控目录之外的本地文件路径。", fix_hint="请先通过面板拖拽上传至工程素材库或常驻 IP 库。", next_action="使用面板上传区上传文件后再绑定。", status_code=403)
                res_src = src_p.resolve()
                if not res_src.exists():
                    raise FileNotFoundError(f"Uploaded asset not found: {res_src}")
                assets_dir = (pdir / "assets").resolve()
                assets_dir.mkdir(parents=True, exist_ok=True)
                local_path = res_src if res_src.is_relative_to(assets_dir) else atomic_copy_file(res_src, assets_dir / res_src.name)
                atype = str(args.get("asset_type") or "image")
                sha = compute_file_sha256(local_path)
                cloud = await self.client.upload_and_register_asset(local_path, asset_type=atype) if (args.get("sync_cloud") and self.auth_store.get_api_key()) else {}
                anchor = {
                    "anchor_id": f"anc_{sha[:8]}", "name": str(args["name"]), "asset_type": atype, "local_path": str(local_path),
                    "sha256": cloud.get("sha256") or sha, "asset_id": cloud.get("asset_id"),
                    "reused_from_cache": cloud.get("reused_from_cache", False), "crop_mode": str(args.get("crop_mode") or "crop"),
                    "aspect_ratio": proj.get("aspect_ratio", "16:9"), "status": "available" if cloud.get("asset_id") else "local_ready",
                }
                proj, pdir = self.projects.add_or_update_anchor(str(pdir), anchor)
                return _json_result({"ok": True, "anchor": anchor, "project": self._enrich_project_urls(proj, pdir)})

            return _json_result(AVTError("UNKNOWN_TOOL", f"Unknown tool: {name}", fix_hint="Check the exact registered MCP tool name via tools/list.", next_action="Use avt_status, avt_doctor, avt_create_project, avt_run_shots, or avt_compose_video.").to_response_dict())
        except Exception as exc:
            if not isinstance(exc, (AVTError, AiTokenError, ValueError, KeyError, FileNotFoundError)):
                logger.exception("Tool %s failed", name)
            return _json_result(classify_exception(exc).to_response_dict())


def create_mcp_server(app: AVTStudioApp) -> Server:
    """Create MCP Server compatible with both mcp>=2.0 (callback kwargs) and mcp 1.x (decorators)."""
    def _res_list() -> list[types.Resource]:
        return [types.Resource.model_validate({"uri": UI_RESOURCE_URI, "name": "Antigravity Video Studio UI", "description": "Commercial 3-column director workbench for AI video & course production.", "mimeType": "text/html;profile=mcp-app", "_meta": app.get_ui_resource_meta()})]

    def _ui_contents(uri: Any) -> types.TextResourceContents:
        if str(uri) != UI_RESOURCE_URI:
            raise ValueError(f"Unknown resource URI: {uri}")
        return types.TextResourceContents.model_validate({"uri": UI_RESOURCE_URI, "mimeType": "text/html;profile=mcp-app", "text": app.read_ui_html(), "_meta": app.get_ui_resource_meta()})

    if hasattr(Server, "list_resources"):
        server = Server("avt")
        server.list_resources()(lambda: asyncio.sleep(0, result=_res_list()))
        server.read_resource()(lambda uri: asyncio.sleep(0, result=_ui_contents(uri).text))
        server.list_tools()(lambda: asyncio.sleep(0, result=app.build_tool_list()))
        server.call_tool()(app.handle_tool_call)
        return server

    async def on_list_res(_c: Any, _p: Any) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=_res_list())

    async def on_read_res(_c: Any, p: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        return types.ReadResourceResult(contents=[_ui_contents(p.uri)])

    async def on_list_tools(_c: Any, _p: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=app.build_tool_list())

    async def on_call_tool(_c: Any, p: types.CallToolRequestParams) -> types.CallToolResult:
        return types.CallToolResult(content=await app.handle_tool_call(p.name, p.arguments))

    return Server("avt", version=SERVER_VERSION, on_list_resources=on_list_res, on_read_resource=on_read_res, on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def _run_stdio(app: AVTStudioApp) -> None:
    server = create_mcp_server(app)
    try:
        init_opts = (
            server.create_initialization_options(NotificationOptions(), {})
            if hasattr(server, "create_initialization_options")
            else InitializationOptions(server_name="avt", server_version=SERVER_VERSION, capabilities=server.get_capabilities(notification_options=NotificationOptions(), experimental_capabilities={}))
        )
        async with mcp.server.stdio.stdio_server() as (r, w):
            await server.run(r, w, init_opts)
    finally:
        app.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Antigravity Video Studio (avt) MCP Server")
    parser.add_argument("--data_dir", default=str(Path.home() / ".gemini" / "config" / "plugin-data" / "avt"))
    parser.add_argument("--ui_html", default=None)
    parser.add_argument("--projects_root", default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", stream=sys.stderr)
    install_log_redaction("avt")
    app = AVTStudioApp(data_dir=Path(args.data_dir), ui_html_path=Path(args.ui_html) if args.ui_html else None, projects_root=Path(args.projects_root) if args.projects_root else None, start_media_daemon=True)
    asyncio.run(_run_stdio(app))


if __name__ == "__main__":
    main()
