"""Antigravity Video Studio (avt) — MCP Server & MCP App host."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
import sys
from pathlib import Path
from typing import Any

import mcp.server.stdio
import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions

from aitoken_client import AiTokenClient, AiTokenError, compute_file_sha256, crop_image_for_aspect
from auth_store import AuthStore, BrowserAuthManager
from budget_guard import BudgetGuardManager
from colab_voice_bridge import bind_voice_results_to_project, build_colab_voice_bundle
from composer import compose_project_video
from media_daemon import MediaDaemon
from motion_renderer import SUPPORTED_TEMPLATES, render_motion_card, resolve_ffmpeg_bin
from project_engine import ProjectManager, compile_shot_prompt
from redaction import install_log_redaction, redact_obj, redact_text

UI_RESOURCE_URI = "ui://avt/app.html"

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


def _json_result(data: Any, *, is_error: bool = False) -> list[types.TextContent]:
    safe = redact_obj(data)
    return [types.TextContent(type="text", text=json.dumps(safe, indent=2, ensure_ascii=False))]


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
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        try:
            ffmpeg = resolve_ffmpeg_bin("ffmpeg")
            ffprobe = resolve_ffmpeg_bin("ffprobe")
            available = True
        except FileNotFoundError:
            available = False
        return {
            "available": available,
            "ffmpeg_path": ffmpeg,
            "ffprobe_path": ffprobe,
        }

    def _enrich_project_urls(self, project: dict[str, Any], project_dir: Path) -> dict[str, Any]:
        """Clone project dict and attach token-gated media_daemon streaming URLs for UI playback."""
        self.media_daemon.register_root(project_dir)
        enriched = json.loads(json.dumps(project))
        enriched["project_dir"] = str(project_dir)
        anchors_by_id = {a["anchor_id"]: a for a in enriched.get("anchors") or []}

        for anc in enriched.get("anchors") or []:
            if anc.get("local_path") and Path(anc["local_path"]).exists():
                anc["media_url"] = self.media_daemon.media_url_for(anc["local_path"])

        for ch in enriched.get("chapters") or []:
            for sh in ch.get("shots") or []:
                sh["compiled_prompt"] = compile_shot_prompt(sh, anchors_by_id)
                for tk in sh.get("takes") or []:
                    vp = tk.get("local_video_path")
                    if vp and Path(vp).exists():
                        tk["media_url"] = self.media_daemon.media_url_for(vp)
                    lf = tk.get("local_last_frame_path")
                    if lf and Path(lf).exists():
                        tk["last_frame_media_url"] = self.media_daemon.media_url_for(lf)

        deliv = enriched.get("deliverables") or {}
        for key in ("subtitled_mp4", "clean_mp4", "srt_path", "ass_path"):
            p = deliv.get(key)
            if p and Path(p).exists():
                deliv[f"{key}_url"] = self.media_daemon.media_url_for(p)
        for ch_item in deliv.get("chapter_pack") or []:
            if ch_item.get("path") and Path(ch_item["path"]).exists():
                ch_item["media_url"] = self.media_daemon.media_url_for(ch_item["path"])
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
        try:
            proj, pdir = self.projects.load_project(project_id_or_dir)
            active_project = self._enrich_project_urls(proj, pdir)
            cost_estimate = self.budget_guard.estimate_project_cost(
                proj,
                currency=auth_status["currency"],
                models_catalog=models or None,
            )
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
            # --- Panel & Account Tools (Model + UI) ---
            _make_tool(
                "open_video_studio",
                "Open the commercial 3-column Antigravity Video Studio workbench (aux_pane & global) showing live balance, models, storyboard, 5D prompt inspector, and asset vault.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string", "description": "Optional project_id, slug, or directory path to focus."},
                    },
                },
                meta=pane_meta,
            ),
            _make_tool(
                "avt_status",
                "Check dual-station auth status (cn.aitoken.tools / aitoken.tools), live account balance & frozen quota, budget guardrails, FFmpeg availability, and active project summary.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                    },
                },
            ),
            _make_tool(
                "avt_login",
                "Start one-click loopback browser authorization for aitoken.tools / cn.aitoken.tools or present the private API Key configuration card (never ask user to paste raw keys into chat!).",
                {
                    "type": "object",
                    "properties": {
                        "station": {"type": "string", "enum": ["cn", "global"], "description": "Target station: cn (CNY) or global (USD)."},
                        "start_browser_auth": {"type": "boolean", "default": True},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_guardrails",
                "View or update budget safety guardrails (account minimum balance floor, default project spend cap, pilot-chapter gate).",
                {
                    "type": "object",
                    "properties": {
                        "min_balance_floor": {"type": "number", "description": "Minimum account balance floor in active station currency (0 disables)."},
                        "default_project_budget": {"type": "number", "description": "Default single-project spend cap in active station currency."},
                        "require_pilot_for_long_projects": {"type": "boolean"},
                        "pilot_shot_threshold": {"type": "integer"},
                    },
                },
            ),
            # --- Full Production Pipeline Tools (Model Visible) ---
            _make_tool(
                "avt_create_project",
                "Create or update a structured video production project (Project -> Chapter[] -> Shot[]) mixing AI video shots and pure-code 60fps motion cards, returning an itemized cost forecast.",
                {
                    "type": "object",
                    "required": ["title", "chapters"],
                    "properties": {
                        "title": {"type": "string"},
                        "slug": {"type": "string"},
                        "track": {"type": "string", "enum": ["education", "ecommerce", "game_cg"], "default": "education"},
                        "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "21:9", "1:1"], "default": "16:9"},
                        "resolution": {"type": "string", "enum": ["480p", "720p", "1080p"], "default": "1080p"},
                        "budget_limit": {"type": "number"},
                        "chapters": {"type": "array", "items": {"type": "object"}},
                        "anchors": {"type": "array", "items": {"type": "object"}},
                    },
                },
            ),
            _make_tool(
                "avt_prepare_anchor",
                "Upload a local product/character image, video, or voice clip to /v1/assets (SHA256 dedup cached), OR generate a character/first-frame anchor image via /v1/images/generations and adapt aspect ratio for Seedance 2.5.",
                {
                    "type": "object",
                    "required": ["anchor_id", "name"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "anchor_id": {"type": "string"},
                        "name": {"type": "string"},
                        "asset_type": {"type": "string", "enum": ["image", "audio", "video"], "default": "image"},
                        "local_path": {"type": "string", "description": "Existing local file path to crop & upload."},
                        "generate_prompt": {"type": "string", "description": "Prompt to generate a fresh anchor image via /v1/images/generations."},
                        "image_model": {"type": "string", "default": "seedream-5.5"},
                        "crop_mode": {"type": "string", "enum": ["crop", "blur_pad", "none"], "default": "crop"},
                        "upload_to_cloud": {"type": "boolean", "default": True},
                    },
                },
            ),
            _make_tool(
                "avt_render_motion_shot",
                "Render a zero-cost pure-code 60fps motion card (formula_steps, concept_diagram, quiz_recap, spec_callout, price_cta, cinematic_title) locally via Pillow + FFmpeg.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string", "description": "Shot ID inside the project to render."},
                        "template": {"type": "string", "enum": list(SUPPORTED_TEMPLATES)},
                        "payload": {"type": "object"},
                        "duration": {"type": "number", "default": 4.0},
                        "aspect_ratio": {"type": "string", "default": "16:9"},
                        "resolution": {"type": "string", "default": "1080p"},
                        "output_path": {"type": "string"},
                    },
                },
            ),
            _make_tool(
                "avt_run_shots",
                "Submit & poll AI video shots and/or render motion cards with resumable checkpoints, Seedance 2.5 draft mode, concurrency control, and budget/pilot guardrails.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_ids": {"type": "array", "items": {"type": "string"}},
                        "chapter_id": {"type": "string"},
                        "pilot_only": {"type": "boolean", "default": False},
                        "approve_pilot": {"type": "boolean", "default": False, "description": "Set true after user approves Chapter 1 pilot to unlock remaining chapters."},
                        "draft": {"type": "boolean", "description": "Override shot draft flag (true = low-cost 480p preview)."},
                        "concurrency": {"type": "integer", "default": 3},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_upgrade_draft",
                "Losslessly upgrade a confirmed 480p Seedance 2.5 draft take to 1080p using its draft_task_id.",
                {
                    "type": "object",
                    "required": ["shot_id"],
                    "properties": {
                        "project_id": {"type": "string"},
                        "shot_id": {"type": "string"},
                        "target_resolution": {"type": "string", "default": "1080p"},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_compose_video",
                "Master the project via FFmpeg: normalize mixed clips, apply BGM voice ducking & EBU R128 loudnorm, burn CJK ASS subtitles (9:16 safe zone aware), write MP4 chapter bookmarks, and export 3 commercial packages (.mp4 subtitled, clean .mp4 + .srt, per-chapter pack).",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "fps": {"type": "integer", "default": 30},
                        "bgm_path": {"type": "string"},
                        "bgm_volume": {"type": "number", "default": 0.14},
                        "enable_loudnorm": {"type": "boolean", "default": True},
                        "burn_subtitles": {"type": "boolean", "default": True},
                        "export_chapter_packs": {"type": "boolean", "default": True},
                    },
                },
                meta=inline_meta,
            ),
            _make_tool(
                "avt_colab_voice_script",
                "Generate a zero-shot voice cloning batch script (CosyVoice 2 / IndexTTS-2) for /colab-gpu, or bind completed voice_result_manifest.json back onto project shots.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "reference_audio_filename": {"type": "string", "default": "teacher_voice_8s.wav"},
                        "reference_transcript": {"type": "string", "default": ""},
                        "engine": {"type": "string", "enum": ["cosyvoice2", "indextts2"], "default": "cosyvoice2"},
                        "bind_manifest_path": {"type": "string", "description": "If provided, binds downloaded Colab voice WAV outputs back to project shots."},
                    },
                },
            ),
            # --- Private UI Interaction Tools (APP_ONLY — hidden from LLM) ---
            _make_tool(
                "app_save_api_key",
                "UI-only: Save user API key privately (0600) with automatic CN/Global station routing.",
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
                "UI-only: Fetch fresh studio snapshot (auth, quota, models, project, media URLs, IP library).",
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
                "UI-only: Compose and export all commercial deliverable packages for the active project.",
                {
                    "type": "object",
                    "properties": {
                        "project_id": {"type": "string"},
                        "burn_subtitles": {"type": "boolean", "default": True},
                        "export_chapter_packs": {"type": "boolean", "default": True},
                    },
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
                "UI-only: Register a locally uploaded file into project anchors and optionally sync to /v1/assets.",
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
                            {
                                "project_id": snap["active_project"]["project_id"],
                                "title": snap["active_project"]["title"],
                                "track": snap["active_project"]["track"],
                                "aspect_ratio": snap["active_project"]["aspect_ratio"],
                                "chapters": len(snap["active_project"].get("chapters") or []),
                                "charged_amount": snap["active_project"].get("charged_amount", 0.0),
                            }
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
                auth_st = self.auth_store.get_public_status()
                est = self.budget_guard.estimate_project_cost(proj, currency=auth_st["currency"])
                return _json_result(
                    {
                        "ok": True,
                        "project_id": proj["project_id"],
                        "project_dir": str(pdir),
                        "cost_estimate": est,
                        "project": self._enrich_project_urls(proj, pdir),
                    }
                )

            if name == "avt_prepare_anchor":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                anchor_id = str(args["anchor_id"])
                asset_type = str(args.get("asset_type") or "image")
                crop_mode = str(args.get("crop_mode") or "crop")
                assets_dir = pdir / "assets"
                assets_dir.mkdir(parents=True, exist_ok=True)

                local_path: Path
                gen_meta: dict[str, Any] | None = None
                if args.get("local_path"):
                    src = Path(str(args["local_path"])).resolve()
                    if not src.exists():
                        raise FileNotFoundError(f"Anchor source file not found: {src}")
                    local_path = assets_dir / src.name
                    if src != local_path:
                        shutil.copy2(src, local_path)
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

            if name == "avt_render_motion_shot":
                if args.get("shot_id"):
                    proj, pdir = self.projects.load_project(args.get("project_id"))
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

                out_p = Path(args.get("output_path") or (self.data_dir / "motion_preview.mp4"))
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

            if name == "avt_run_shots":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                if args.get("approve_pilot"):
                    proj["pilot_approved"] = True
                    self.projects.save_project(proj, pdir)
                auth_st = self.auth_store.get_public_status()
                avail_bal: float | None = None
                if auth_st["authenticated"]:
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
                    concurrency=int(args.get("concurrency") or 3),
                    currency=auth_st["currency"],
                    available_balance=avail_bal,
                )
                proj, pdir = self.projects.load_project(str(pdir))
                return _json_result(
                    {
                        "ok": True,
                        "run": run_res,
                        "project": self._enrich_project_urls(proj, pdir),
                    }
                )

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

            if name in ("avt_compose_video", "app_compose_project"):
                proj, pdir = self.projects.load_project(args.get("project_id"))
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
                )
                proj["deliverables"] = deliv
                self.projects.save_project(proj, pdir)
                return _json_result(
                    {
                        "ok": True,
                        "deliverables": self._enrich_project_urls(proj, pdir)["deliverables"],
                        "project": self._enrich_project_urls(proj, pdir),
                    }
                )

            if name == "avt_colab_voice_script":
                proj, pdir = self.projects.load_project(args.get("project_id"))
                if args.get("bind_manifest_path"):
                    bound = bind_voice_results_to_project(proj, Path(str(args["bind_manifest_path"])))
                    self.projects.save_project(proj, pdir)
                    return _json_result({"ok": True, "bound": bound, "project": self._enrich_project_urls(proj, pdir)})
                bundle = build_colab_voice_bundle(
                    project=proj,
                    reference_audio_filename=str(args.get("reference_audio_filename") or "teacher_voice_8s.wav"),
                    reference_transcript=str(args.get("reference_transcript") or ""),
                    engine=str(args.get("engine") or "cosyvoice2"),
                    output_dir=pdir / "assets" / "colab_voice",
                )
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

            if name == "app_reroll_shot":
                if args.get("updates"):
                    self.projects.update_shot_5d(args.get("project_id"), str(args["shot_id"]), dict(args["updates"]))
                proj, pdir = self.projects.load_project(args.get("project_id"))
                ch, shot, idx = self.projects.find_shot(proj, str(args["shot_id"]))
                prev_shot = ch["shots"][idx - 1] if idx > 0 else None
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
                local_path = Path(str(args["local_path"])).resolve()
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

            return _json_result({"ok": False, "error": f"Unknown tool: {name}"}, is_error=True)
        except AiTokenError as exc:
            return _json_result({"ok": False, "error": redact_text(str(exc)), "status_code": exc.status_code}, is_error=True)
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            return _json_result({"ok": False, "error": redact_text(str(exc))}, is_error=True)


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

    # MCP SDK v1.x decorator-based Server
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

    # MCP SDK v2.x callback-based Server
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
        version="0.1.0",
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
                server_version="0.1.0",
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
