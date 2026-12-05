# 赛道手册：游戏 CG、Boss 登场与电影过场 (`game_cg`)

## 适用场景
- **Boss 登场演出与二阶段变身过场**（20s–45s 高燃预告/引擎内播片）。
- **英雄大招演示、世界观概念 PV、独立游戏章节片头/结局过场**（Unity / Unreal / Godot 直接导入）。

---

## 黄金节奏模板（精确到秒 · 22 秒「蓄力 → 爆发 → 余韵」三段式）

> 游戏 CG 贵在**克制留白 + 动作无缝衔接 + 声场层次**：台词少而精（`2.5–3.5 字/秒`），留足空间给低频音效与交响动态！

| 时间段 | 镜号 | 节拍定位 | 推荐引擎与配置 | 导演与声效要点 |
| :--- | :--- | :--- | :--- | :--- |
| **00:00–00:04** (4s) | `s01` | **电影宽银幕黑幕字卡** | `motion_card` (`cinematic_title`, `¥0.00`) | 2.39:1 影院黑边 + 漂浮火星 + 章节铭牌，定下史诗基调 |
| **00:04–00:10** (6s) | `s02` | **蓄力：威压与环境异变** | `ai_video` (`seedance-2.5`, `draft=True`, 低机位慢推) | 龟裂石砖、悬浮尘埃、眼瞳/符文亮起；管风琴与次低音铺垫 |
| **00:10–00:16** (6s) | `s03` | **爆发：尾帧无缝续接大招** | `ai_video` (`chain_from_previous_last_frame=True`, `draft=True`) | 自动承接 `s02` 尾帧姿势拔剑/斩击，能量冲击波震散风雪 |
| **00:16–00:22** (6s) | `s04` | **余韵：战后剪影或游戏落版** | `ai_video` (`chain_from_previous_last_frame=True`) 或 `cinematic_title` | 灰烬缓缓飘落、轮廓逆光定格，留出 2 秒高对比封面帧 |

---

## 完整可抄 `avt_create_project` JSON 示例

```json
{
  "title": "宽银幕 Boss 登场：深渊领主阿尔托斯",
  "slug": "cg_abyss_lord_21x9",
  "track": "game_cg",
  "aspect_ratio": "21:9",
  "resolution": "1080p",
  "budget_limit": 25.0,
  "auto_animatic": true,
  "chapters": [
    {
      "chapter_id": "ch01",
      "title": "ACT I · 苍穹坠落之夜",
      "shots": [
        {
          "shot_id": "s01",
          "title": "电影章节黑幕铭牌",
          "kind": "motion_card",
          "duration": 4,
          "motion_template": "cinematic_title",
          "dialogue": "千年封印崩裂之夜，深渊王座再次苏醒。",
          "motion_payload": {
            "chapter_label": "ACT I  ·  THE ECLIPSE",
            "title": "苍穹坠落之夜",
            "subtitle": "深渊领主 · 阿尔托斯",
            "dialogue": "“凡人，你们惊扰了沉睡千年的灰烬。”"
          }
        },
        {
          "shot_id": "s02",
          "title": "蓄力：黑曜石王座龟裂燃火",
          "kind": "ai_video",
          "duration": 6,
          "model": "seedance-2.5",
          "mode": "text_to_video",
          "resolution": "480p",
          "draft": true,
          "action_prompt": "暴风雪肆虐的破碎哥特圣殿中央，身披黑曜石重甲的巨型深渊领主从王座缓缓抬头，头盔面甲缝隙骤然燃起灼热熔岩金光，脚下石砖在无形威压中寸寸龟裂，细碎火星逆风悬浮升起。",
          "style_tags": ["UE5 暗黑写实", "电影宽银幕"],
          "camera": "低机位仰拍缓慢稳定推进",
          "lighting": "冰冷蓝月顶光与灼热熔岩逆光强反差",
          "dialogue": "凡人，你们惊扰了沉睡千年的灰烬。",
          "sfx_prompt": "沉重管风琴低鸣、重甲金属摩擦、石砖开裂与次低音震动",
          "no_embedded_text": true
        },
        {
          "shot_id": "s03",
          "title": "爆发：尾帧续接巨剑斩裂大地",
          "kind": "ai_video",
          "duration": 6,
          "model": "seedance-2.5",
          "mode": "first_frame",
          "resolution": "480p",
          "draft": true,
          "chain_from_previous_last_frame": true,
          "action_prompt": "无缝承接上一帧姿态，深渊领主猛然起身单手拔出燃烧炽白烈焰的巨型符文大剑，顺势重劈大地，炽烈环形冲击波瞬间将四周积雪与烟尘向镜头方向席卷震散。",
          "style_tags": ["UE5 暗黑写实", "高燃粒子爆发"],
          "camera": "低机位半圆加速环绕拉远，伴随轻微冲击震颤",
          "lighting": "烈焰爆闪高动态明暗对比，飞溅火星拖尾",
          "dialogue": "",
          "sfx_prompt": "巨剑出鞘金属长鸣、烈焰爆燃轰响与交响铜管高潮",
          "no_embedded_text": true
        },
        {
          "shot_id": "s04",
          "title": "余韵落版与发售信息卡",
          "kind": "motion_card",
          "duration": 4,
          "motion_template": "cinematic_title",
          "dialogue": "",
          "motion_payload": {
            "chapter_label": "ABYSS CHRONICLES",
            "title": "深渊纪元",
            "subtitle": "WISHLIST NOW ON STEAM",
            "dialogue": ""
          }
        }
      ]
    }
  ]
}
```

---

## 游戏 CG 避坑清单
1. **画幅先对齐目标媒介**：预告片/B站高燃短片选 `21:9`（`cinema_21x9` 预设，24fps 电影感）；直接导入 Unity / Unreal / Godot 播放的游戏内过场选 `16:9`（1080p）。
2. **连贯大动作必用尾帧续接**：凡是“蓄力 → 挥砍 → 冲击波”的连续动作，把后镜设 `chain_from_previous_last_frame=True`（或后期调 `avt_extract_frame(shot_id="s02", action="chain_to_next")`），`avt` 自动抽尾帧、适配画幅、缓存 SHA256 并锁为下一镜首帧！
3. **禁止在单镜里堆叠 3 种矛盾运镜**：如同时写“推镜头+旋转360度+航拍俯冲”必然崩帧；1 个镜头只选 1 种明确主运镜（详见 [prompt-recipes.md](./references/prompt-recipes.md)）。
4. **角色立绘/概念图先锚定**：若开发者有 Boss 或主角原画，先经 `avt_prepare_anchor` 注册绑定至 `s02`，防止跨镜盔甲/武器样式漂移。
5. **引擎直用交付**：导出后重点把 **无字幕母片 `<slug>_clean.mp4` + `.srt`/`.vtt`** 交给开发者，直接进引擎做多语言本地化字幕轨。
