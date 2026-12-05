# 实战提示词配方宝典 (`prompt-recipes`)

本手册浓缩 **Antigravity Video Studio (`avt`)** 五维提示词工程的实战词库，助 AI 1 次写出高成功率、零废片的商业级分镜 Prompt。

---

## 1. 物理动作动词表（`action_prompt` 核心）

**铁律**：写清 **「起始状态 → 触发动作 → 物理反馈」**，拒绝抽象静态形容词（如“非常震撼”“很有科技感”“十分可爱”）。

| 场景类别 | 高表现力物理动词（中 / EN） | 避免使用的空洞词 |
| :--- | :--- | :--- |
| **角色微表情与交互** | 眨眼抬头微笑 (`blinks and looks up with a warm smile`)、低头翻阅 (`flips through`)、鼓腮吹哨 (`puffs cheeks and blows a whistle`)、伸手轻点 (`reaches out and gently taps`) | 显得很聪明、很开心、充满活力 |
| **商品质感与流体** | 缓流倾倒 (`pours smoothly in a steady ribbon`)、水珠沿壁滑落 (`condensation droplets slide down the matte surface`)、指尖轻旋 (`rotates effortlessly between fingertips`)、热气袅袅升腾 (`wisps of steam curl upward`) | 高端大气、很有质感、细节丰富 |
| **CG 冲击与粒子** | 寸寸龟裂 (`fractures outward crack by crack`)、火星逆风悬浮 (`embers drift upward against the wind`)、轰然重劈 (`slams downward with heavy inertia`)、环形气浪震散尘雪 (`circular shockwave blasts snow and dust radially`) | 极其史诗、超强特效、震撼登场 |
| **物理/科普演示** | 匀速滑行 (`glides at constant velocity`)、齐刷刷抬起 (`lifts in unison`)、逐级展开 (`unfolds step by step`)、弹簧压缩回弹 (`compresses and rebounds cleanly`) | 科学严谨、直观易懂 |

---

## 2. 干净运镜词典（`camera` 字段）

**铁律**：**单镜只用 1 种主运镜**！叠加互相冲突的镜头运动会导致背景融化与主体变形。

| 运镜类型 | 中文配方 | English Equivalent | 适用节拍 |
| :--- | :--- | :--- | :--- |
| **稳定缓推** | `中景平视缓慢推进` | `Medium eye-level slow dolly-in` | 情绪聚焦、悬念引入、主角特写 |
| **微距环绕** | `极近景微距缓慢环绕 30 度` | `Macro close-up slow 30-degree orbit` | 商品材质高光、食物/饮品特写 |
| **固定三脚架** | `固定机位中景，画面稳如三脚架` | `Locked-off static tripod medium shot` | 精确动作教学、物理对照实验 |
| **低机位仰拍** | `低机位仰拍缓慢推进` | `Low-angle hero shot, steady push-in` | Boss 登场、建筑/机甲压迫感 |
| **水平跟拍** | `中景横移平稳跟随主体` | `Smooth lateral tracking shot` | 人物行走、太空飞船匀速运动 |
| **冲击拉远** | `快速拉远伴随轻微冲击震颤` | `Rapid pull-back with subtle impact shake` | 技能爆发、爆破收招瞬间 |

---

## 3. 光影与质感词典（`lighting` & `style_tags`）

| 视觉风格 | `style_tags` 建议 | `lighting` 精准配方 |
| :--- | :--- | :--- |
| **皮克斯/科普 3D** | `["皮克斯 3D 卡通", "明亮清晨草地"]` | `温暖清晨侧逆光，柔和漫反射与自然草地投影` |
| **绘本水彩故事** | `["吉卜力绘本水彩", "柔和纸纹"]` | `午后林间丁达尔柔光，低饱和温暖色调` |
| **电商高级棚拍** | `["微距流光", "高反差棚拍"]` | `柔光箱顶光配锐利金属边缘轮廓光，干净暗灰背景` |
| **居家自然种草** | `["自然居家实景", "电影浅景深"]` | `真实窗边自然散射日光，温暖居家木质反光` |
| **暗黑奇幻 CG** | `["UE5 暗黑写实", "电影宽银幕"]` | `冰冷蓝月轮廓光与熔岩暖橙内发光强冷暖对比` |

---

## 4. 音画字幕防漂移口诀（`dialogue` & `sfx_prompt`）

1. **语速黄金区间**：
   - 教育科普：**`3.8–4.5 字/秒`**（10 秒 ≈ 38–44 字）；
   - 电商带货：**`4.2–4.8 字/秒`**（5 秒 ≈ 21–24 字）；
   - 游戏 CG：**`2.5–3.5 字/秒`**（留白给交响与音效，爆发镜头可设 `dialogue: ""` 纯音效）。
2. **断句规则**：每 12–16 个汉字放一个自然逗号/句号，便于 FFmpeg 字幕自动分页（单行不挤压、不折成 3 行遮脸）。
3. **音效分层公式 (`sfx_prompt`)**：`[1 个标志性前景音效] + [1 个持续环境/配乐铺底]`，例：
   - 教育：`清脆口哨声 + 轻快木琴与草地微风`
   - 电商：`清脆金属弹指声 + 干脆低频鼓点节拍`
   - 游戏 CG：`巨剑出鞘长鸣 + 管风琴低频与暴风雪风声`
4. **防乱码铁律**：所有 `ai_video` 镜头保持 `no_embedded_text=True`；绝不在 `action_prompt` 里写“屏幕上浮现大字 XXX”。

---

## 5. 多平台安全区与高点击率封面帧秘籍

| 平台预设 (`platform_preset`) | 画幅与帧率 | 安全区避让重点 | 字幕与 UI 落位 |
| :--- | :--- | :--- | :--- |
| `douyin_9x16` | `1080×1920` · 30fps · `-14 LUFS` | 顶部 `12%` 状态栏、底部 `22%` 文案与小黄车、右侧 `14%` 点赞评论 | 字幕与 CTA 全部上移至 `24%` 以上中下黄金区 |
| `bilibili_16x9` | `1920×1080` · 30fps · `-16 LUFS` | 四周 `5%`（`90%` 标题字幕安全框） | 底部居中单行或双行高对比字幕 |
| `cinema_21x9` | `2520×1080` · 24fps · `-16 LUFS` | 上下 `12%` 电影遮幅参考区 | 影院字幕贴近下黑边上方居中 |
| `square_1x1` | `1080×1080` · 30fps · `-15 LUFS` | 四周 `6%` 裁切安全边距 | 主体严格居中，信息流滚动一眼识别 |

**高 CTR 封面帧挑选诀窍 (`avt_extract_frame`)**：
- 优先挑**动作峰值前 0.3 秒**（角色眼神直视镜头、商品倾倒高光、Boss 拔剑亮瞳瞬间），避开剧烈运动模糊帧；
- 可在工作台监视器拖动进度条停到最完美一帧点击「抽封面」，或由 AI 调用 `avt_extract_frame(shot_id=..., action="cover", timestamp=...)` 精准落盘 `cover.jpg`。
