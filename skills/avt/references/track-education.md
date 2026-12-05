# 赛道手册：教育科普与多章节精品网课 (`education`)

## 适用场景
- **40s–90s 趣味知识微课**：家长讲题（鸡兔同笼、分数通分、光合作用、成语典故）、公众号/B站/视频号日更科普。
- **10–45 分钟多章节精品课**：讲师/机构系列课，统一虚拟导师 IP + 零误差动态公式板书 + MP4 章节书签 + 分章视频包。

---

## 黄金节奏模板（精确到秒 · 60 秒标准结构）

> 口播语速铁律：**`3.8–4.5 字/秒`**（每 10 秒控制在 38–44 字，给孩子留出看图理解的呼吸感）。

| 时间段 | 镜号 | 节拍定位 | 推荐引擎与模板 | 目标字数 | 导演要点 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **00:00–00:10** (10s) | `s01` | **情境悬念钩子** | `ai_video` (`seedance-2.5`, `reference`, `draft=True`) | 32–42 字 | 抛出具象生活难题，虚拟导师出场建立亲和力 |
| **00:10–00:22** (12s) | `s02` | **直觉比喻演绎** | `ai_video` (`first_frame` 尾帧续接或 `reference`, `draft=True`) | 40–50 字 | 先用物理动画建立直觉（如吹口哨齐抬两只脚），**绝不提前塞公式** |
| **00:22–00:34** (12s) | `s03` | **分步公式推导** | `motion_card` (`formula_steps`, `¥0.00`) | 42–50 字 | 纯代码 60fps 逐行点亮算式，100% 零错字，口播与步骤逐一呼应 |
| **00:34–00:46** (12s) | `s04` | **核心图谱/易错对比** | `motion_card` (`concept_diagram`, `¥0.00`) | 40–48 字 | 提炼 3 个记忆锚点或常见误区对比，加深迁移理解 |
| **00:46–00:56** (10s) | `s05` | **随堂小测与口诀收尾** | `motion_card` (`quiz_recap`, `¥0.00`) | 34–42 字 | 给出换数小例题 + 3 秒停顿思考 + 一句话押韵口诀收尾 |

**成本效果**：60 秒全片仅需 2 个 AI 镜头（22 秒 480p 样片约 `¥0.55`，升级 1080p 约 `¥2.31`），后半段 38 秒全是 `¥0.00` 60fps 高清板书！

---

## 完整可抄 `avt_create_project` JSON 示例

```json
{
  "title": "60秒趣味讲题：鸡兔同笼抬脚魔法",
  "slug": "edu_chicken_rabbit_60s",
  "track": "education",
  "aspect_ratio": "16:9",
  "resolution": "1080p",
  "budget_limit": 15.0,
  "auto_animatic": true,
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
          "resolution": "480p",
          "draft": true,
          "anchor_ids": ["anc_owl"],
          "action_prompt": "清晨阳光洒在卡通农场草地上，戴圆框眼镜的猫头鹰博士低头查看木质点名板，面前几只毛茸茸的小鸡和白兔好奇探头眨眼，随后博士抬头微笑抛出谜题。",
          "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"],
          "camera": "中景平视缓慢推进",
          "lighting": "温暖清晨侧逆光，柔和地面投影",
          "dialogue": "农场里一共有 35 个头、94 只脚，不列方程，怎么 3 秒算出有几只小鸡和小兔呢？",
          "sfx_prompt": "清晨清脆鸟鸣与轻快木琴节奏铺底",
          "no_embedded_text": true
        },
        {
          "shot_id": "s02",
          "title": "吹哨抬脚魔法演绎",
          "kind": "ai_video",
          "duration": 12,
          "model": "seedance-2.5",
          "mode": "first_frame",
          "resolution": "480p",
          "draft": true,
          "chain_from_previous_last_frame": true,
          "anchor_ids": ["anc_owl"],
          "action_prompt": "承接上一帧，猫头鹰博士举起金色口哨清脆吹响，草地上的小鸡齐刷刷抬起双脚一屁股坐到草地上；小白兔抬起两只前爪，稳稳用后腿站立并得意地挥手。",
          "style_tags": ["皮克斯 3D 卡通", "明亮清晨草地"],
          "camera": "中景横移展示草地全景",
          "lighting": "通透日光，毛发柔和边缘光",
          "dialogue": "吹一声口哨，让每只动物齐刷刷抬起两只脚——小鸡坐下了，还稳稳站着的就全是小兔子！",
          "sfx_prompt": "清脆口哨声、俏皮弹跳音效与轻快弦乐",
          "no_embedded_text": true
        },
        {
          "shot_id": "s03",
          "title": "抬脚法分步竖式板书",
          "kind": "motion_card",
          "duration": 12,
          "motion_template": "formula_steps",
          "dialogue": "35 只动物各抬 2 只脚，共抬起 70 只；94 减 70 还剩 24 只脚全是兔后腿，除以 2 就得 12 只兔！",
          "motion_payload": {
            "badge": "抬脚法 · 3步秒解",
            "title": "35 个头 · 94 只脚",
            "steps": [
              { "expr": "35 × 2 = 70 (只)", "note": "全部动物同时抬起 2 只脚" },
              { "expr": "94 - 70 = 24 (只)", "note": "地上剩下的全是兔子后腿" },
              { "expr": "24 ÷ 2 = 12 (只兔)", "note": "小鸡 = 35 - 12 = 23 只" }
            ],
            "takeaway": "吹哨齐抬两只脚，剩脚除以二得兔！"
          }
        },
        {
          "shot_id": "s04",
          "title": "随堂互动与口诀收尾",
          "kind": "motion_card",
          "duration": 10,
          "motion_template": "quiz_recap",
          "dialogue": "考考你：换成 20 个头、54 只脚，有几只小兔子？记住口诀：总脚减假设，差额除腿差！",
          "motion_payload": {
            "question": "举一反三：20 个头、54 只脚，兔子有几只？",
            "answer": "(54 - 20×2) ÷ 2 = 7 只兔 · 13 只鸡",
            "recap": "总脚减假设，差额除腿差，3 秒出答案！"
          }
        }
      ]
    }
  ]
}
```

---

## 教育赛道避坑清单
1. **严禁让 AI 视频写数字和公式**：AI 模型渲染中文板书与算式极易乱码，所有计算步骤、定理、思维导图必须交给 `formula_steps` / `concept_diagram` / `quiz_recap`。
2. **先定妆再开拍，跨章节锁死同一 IP**：无现成形象时先用 `avt_prepare_anchor(generate_prompt=...)` 生成 1 张干净三视图或半身定妆图并获用户确认，后续全部镜头复用同一 `anchor_id`（SHA256 自动去重）。
3. **多章节长课强制首章试拍门禁**：超过 1 章或 AI 镜 ≥8 个时，首轮必须传 `avt_run_shots(pilot_only=True)` 跑通第 1 章并拉起 `open_video_studio` 给用户审阅，确认画风与音色后再传 `approve_pilot=True`。
4. **讲师统一音色策略**：60 秒单集直接用 Seedance 原生有声最快；10 分钟以上系列课建议搭配 `avt_colab_voice_script` + `/colab-gpu`（CosyVoice 2），确保全课音色零漂移。
5. **交付双包意识**：使用 `avt_compose_video(platform_preset="bilibili_16x9")` 自动导出「含字幕直发版」+「无字幕母片 + `.srt/.vtt`」（方便老师上传网课平台或剪映二次包装）。
