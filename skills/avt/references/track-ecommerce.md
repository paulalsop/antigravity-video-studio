# 赛道手册：商品展示、带货与信息流广告 (`ecommerce`)

## 适用场景
- **15s–30s 竖屏爆款带货广告**（抖音、小红书、视频号、TikTok / Reels，默认 `9:16`）。
- **主图头图与详情页展示视频**（淘宝/京东/亚马逊，可选 `1:1` 或 `16:9`）。

---

## 黄金节奏模板（精确到秒 · 15 秒高转化 4 拍结构）

> 竖屏带货节奏紧凑：语速 **`4.2–4.8 字/秒`**，前 3 秒必须完成视觉痛点对比，后 7 秒用 `$0` 零错字卖点卡与价格卡强势收口！

| 时间段 | 镜号 | 节拍定位 | 推荐引擎与模板 | 目标字数 | 转化目标 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **00:00–00:04** (4s) | `s01` | **前 3 秒痛点强钩子** | `ai_video` (`seedance-2.5`, `first_frame`, `draft=True`) | 16–20 字 | 用反差动作留住划屏手指（厚重/生锈旧物 → 轻盈新品） |
| **00:04–00:09** (5s) | `s02` | **锁定实物质感演示** | `ai_video` (`first_frame` / `reference`, `draft=True`) | 20–24 字 | 100% 锁死商品外观与材质反光，严防 Logo/瓶型变形 |
| **00:09–00:12** (3s) | `s03` | **核心卖点胶囊拆解** | `motion_card` (`spec_callout`, `¥0.00`) | 13–16 字 | 飞入 3–4 条精准核心参数（零错字中文数字与单位） |
| **00:12–00:15** (3s) | `s04` | **价格锚点与限时 CTA** | `motion_card` (`price_cta`, `¥0.00`) | 13–16 字 | 原价划线 + 醒目到手价 + 权益条，避开抖音底部 22% 遮挡区 |

**成本效果**：15 秒完整竖屏带货片仅 9 秒 AI 镜头——`480p` 样片全片约 `¥0.23`，确认后精选直升 `1080p` 仅约 `¥0.95`！

---

## 完整可抄 `avt_create_project` JSON 示例

```json
{
  "title": "15秒痛点带货：TI-LITE 纯钛羽量保温杯",
  "slug": "ecom_titanium_cup_15s",
  "track": "ecommerce",
  "aspect_ratio": "9:16",
  "resolution": "1080p",
  "budget_limit": 10.0,
  "auto_animatic": true,
  "chapters": [
    {
      "chapter_id": "ch01",
      "title": "15秒竖屏爆款结构",
      "shots": [
        {
          "shot_id": "s01",
          "title": "前3秒通勤痛点钩子",
          "kind": "ai_video",
          "duration": 4,
          "model": "seedance-2.5",
          "mode": "first_frame",
          "resolution": "480p",
          "draft": true,
          "anchor_ids": ["anc_cup"],
          "action_prompt": "自然晨光办公室桌面上，一只手利落推开沉重老旧的不锈钢杯，另一只手两根手指轻盈拎起磨砂银色纯钛保温杯，杯身金属光泽细腻流转。",
          "style_tags": ["高反差棚拍", "自然居家实景"],
          "camera": "近景微距平稳推进",
          "lighting": "柔和窗光配精致高光轮廓线",
          "dialogue": "别再背半斤重的旧杯子啦！这支纯钛杯比手机还轻。",
          "sfx_prompt": "清脆金属轻敲声与动感节拍鼓点切入",
          "no_embedded_text": true
        },
        {
          "shot_id": "s02",
          "title": "微距倾倒与杯身质感",
          "kind": "ai_video",
          "duration": 5,
          "model": "seedance-2.5",
          "mode": "reference",
          "resolution": "480p",
          "draft": true,
          "anchor_ids": ["anc_cup"],
          "action_prompt": "保持纯钛保温杯外形与磨砂金属质感完全一致，琥珀色热美式咖啡缓缓倒入敞开的纯钛内胆，细腻热气升腾，水珠沿杯外壁轻轻滑落。",
          "style_tags": ["微距流光", "电影浅景深"],
          "camera": "极近景微距缓慢环绕 30 度",
          "lighting": "暖色逆光打亮水汽，冷调背景高对比",
          "dialogue": "99.9% 纯钛抑菌内胆，泡咖啡泡茶绝不串味发腥！",
          "sfx_prompt": "细腻倾倒液体声与轻快电子鼓点",
          "no_embedded_text": true
        },
        {
          "shot_id": "s03",
          "title": "四大硬核卖点胶囊",
          "kind": "motion_card",
          "duration": 3,
          "motion_template": "spec_callout",
          "dialogue": "整杯仅重 185 克，24 小时锁温保冰，通通一应俱全。",
          "motion_payload": {
            "brand": "TI-LITE 旗舰纯钛",
            "title": "四大升级理由",
            "specs": [
              "99.9% 医用级纯钛抑菌内胆",
              "仅重 185g · 比手机更轻盈",
              "24 小时双层真空锁温保冰",
              "咖啡 / 牛奶 / 果汁零串味"
            ]
          }
        },
        {
          "shot_id": "s04",
          "title": "限时到手价 CTA 收口",
          "kind": "motion_card",
          "duration": 3,
          "motion_template": "price_cta",
          "dialogue": "今天直降 120 到手 179，点左下角立即锁定！",
          "motion_payload": {
            "headline": "源头直降 · 限时福利",
            "original_price": "¥299",
            "deal_price": "¥179",
            "perks": ["顺丰包邮", "30天免费试用", "赠杯刷"],
            "cta_text": "点击下方链接 · 锁定羽量纯钛体验"
          }
        }
      ]
    }
  ]
}
```

---

## 电商广告避坑清单
1. **实物图优先，严防“画歪商品”**：先问用户要 1–3 张白底或实拍商品图，用 `avt_prepare_anchor` 锁定；**竖屏 `9:16` 遇到横图或方图时优先 `crop_mode="blur_pad"`**（毛玻璃留白），或打开 `open_video_studio` 对比裁切效果，绝不切掉瓶盖或包装边！
2. **强制 `480p` 样片先验**：广告镜头极易因小幅变形返工，必须先跑 `draft=True`，让用户在监视器核对商品还原度，确认无变形后再对通过镜头执行 `avt_upgrade_draft` 升 `1080p`。
3. **严禁让 AI 渲染中文价格、折扣与参数**：所有“立减 ¥120”“99.9% 纯钛”一律用 `spec_callout` / `price_cta` 纯代码卡片。
4. **抖音 / 小红书 `9:16` 安全区红线**：导出时传 `avt_compose_video(platform_preset="douyin_9x16")`，确保字幕和价格锚点稳居底部 22% 文案小黄车区上方、避开右侧 14% 互动按钮栏；打开工作台按 `G` 可目视复检。
5. **封面帧定点击率**：完成后调用 `avt_extract_frame(shot_id="s02", action="cover", timestamp=2.5)` 抽取最具食欲/质感的高光瞬间作为 `cover.jpg`。
