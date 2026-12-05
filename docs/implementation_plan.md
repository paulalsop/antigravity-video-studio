# Antigravity Video Studio (`avt`) 插件架构与实施方案

## Goal Description

打造 **Antigravity Video Studio**（插件标识与斜杠命令：`/avt`，界面展示名：`Antigravity Video Studio`），一款面向普通用户、教师、商家与独立游戏开发者的**低门槛、零废片、长短通吃**视频制作插件，底层对接自有视频与多模态网关 **`aitoken.tools`（国际站 USD）** 与 **`cn.aitoken.tools`（国内站 CNY）**。

插件聚焦以下三大**无复杂文戏、无繁琐运镜、商业与实用价值极高**的黄金赛道，并支持从 **15 秒短视频**弹性扩展到 **45 分钟完整课程大片**：

1. **游戏 CG 与过场动画（Game CG & Cutscenes）**：Boss 登场、技能大招演出、章节开场/结局过场、世界观宣传片（支持 `last_frame_url` 跨镜头无缝续接 + 代码级电影黑边/烫金章节字卡）。
2. **商品、带货、广告与营销视频（Product & Marketing Ads）**：黄金前 3 秒痛点钩子、实物 100% 锁定动态展示、卖点视觉化拆解、价格贴片与促销行动号召（CTA）。
3. **教育教学知识点与精品网课（Education & Knowledge Explainers）**：从家长 1 分钟给孩子定制一道“鸡兔同笼”趣味动画短片，到老师制作一节 **45 分钟多章节精品动画课**（支持 **Seedance 情景故事动画 + 纯代码高精度动态板书/公式几何动效**混排）。

核心设计哲学：**“前期靠导演 Skill 与定妆图把抽卡率压到趋近于零；中期靠弹性工程状态机与样片升成片（`draft` -> `1080p`）严控预算；后期靠程序化动效与本地 FFmpeg 自动完成专业级合成。”**

---

## User Review Required

> [!IMPORTANT]
> **1. 插件命名与当前工作目录说明（`avt` vs `/Users/a1/Desktop/work/gvp`）**
> - `/avt`（**A**ntigravity **V**ideo s**T**udio，同时呼应 `aitoken.tools`）3 个字母极好敲，且与现有已装插件（`colab-gpu`、`hyper3d`、`swarm`）零冲突，非常适合作为插件全局唯一 `name` 与安装目录 `~/.gemini/config/plugins/avt`。
> - 由于当前 Antigravity 窗口挂载的工作区根目录是 `/Users/a1/Desktop/work/gvp`，如果在会话中途直接重命名 `gvp` 文件夹会导致当前 IDE 工作区断连。建议**先在当前工作区 `/Users/a1/Desktop/work/gvp` 内完成全部仓库开发，并通过 `./install.sh` 安装到 `~/.gemini/config/plugins/avt`**（所有路径均基于 `${PLUGIN_ROOT}` 与 `${PLUGIN_DATA}` 动态解析，开发完成后你随时可以把源码目录改名为 `avt` 而不会破坏任何配置）。

> [!WARNING]
> **2. `aitokenexchange` 代码边界保护（未获明确授权绝不修改）**
> - 插件本体（`avt`）内置 **双鉴权通道**：① 面板私密粘贴 `sk-cn-...` / `sk-...` API Key（`0600` 权限存 `${PLUGIN_DATA}`，现成即用）；② 本地 `127.0.0.1` 临时回调服务（复刻 `colab-gpu` 的一键网页登录回跳体验）。
> - 下文专门独立列出了 `aitokenexchange` 前端新增 `/cli-auth` 授权回调页的最小化方案（复用现有 `/portal/auth/*` 防刷保护与 `POST /portal/keys` 接口，无需改后端数据库）。**在你明确发出“允许修改 `aitokenexchange`”指令前，我不会改动 `/Users/a1/Desktop/work/aitokenexchange` 的任何文件。**

> [!NOTE]
> **3. 与 `/colab-gpu` 开源语音克隆的弹性联动**
> - **默认零门槛档**：不依赖 GPU，直接使用 Seedance 2.5 / 2.0 原生有声能力（同步对白+音效）+ 本地 FFmpeg 压制 100% 准确字幕，装好即用。
> - **可选名师/IP音色克隆档**：仅在用户需要“克隆本人/特定老师音色”或“45 分钟长课锁死统一音色”时启用；由 Agent 自动调用 `colab_status` 优先复用已开运行时，未开卡时按 `["T4", "L4", "A100", "G4"]` 自动回退挑能开到的卡部署开源零样本 TTS（如 CosyVoice 2 / IndexTTS-2），输出音频既可作为 `reference_audio` 配合虚拟形象喂给 Seedance 2.5 对口型（规避真人脸 `PrivacyInformation` 拦截），也可在本地混音。

---

## System Architecture & End-to-End Workflows

```mermaid
flowchart TD
    User["用户需求 (一句话讲题 / 商品图带货 / 游戏CG / 45分钟网课)"] --> Skill["AVT 导演 Skill (三赛道编剧方法论)"]
    Skill --> Align["Step 1: 深度策划与沟通确认 (受众/比喻/痛点钩子/画风/时长预算)"]
    Align --> Anchor["Step 2: 零抽卡视觉锚定与配音准备"]

    subgraph AnchorStage["防抽卡资产锁定层"]
        A1["实物图/立绘上传 (/v1/uploads -> /v1/assets)"]
        A2["无图生成定妆图/首帧 (Gemini 4 生图 或 /v1/images/generations)"]
        A3["可选: Colab GPU 零样本语音克隆 (复用现成卡或 T4->L4->A100->G4 回退)"]
    end

    Anchor --> A1 & A2 & A3
    A1 & A2 & A3 --> Engine["Step 3: AVT 弹性工程制片引擎 (Project -> Chapters -> Shots)"]

    subgraph RenderEngine["双擎混排渲染层"]
        ShotAI["AI 视频镜头 (/v1/videos/generations: Seedance 2.5 / Flash / Mini / Wan 3.0)"]
        ShotDraft["商业/CG先跑 480p draft=true 样片 -> 确认后 draft_task_id 直升 1080p"]
        ShotCode["纯代码动效镜头 (Python 矢量动态板书/公式推导/营销价格卡/CG章节黑幕 -> 60fps MP4)"]
    end

    Engine --> ShotAI & ShotCode
    ShotAI --> ShotDraft
    ShotDraft & ShotCode --> Post["Step 4: FFmpeg 自动母带合成 (转场拼接 + 响度均衡 + 精准ASS字幕/贴片 + 断点增量重拼)"]
    Post --> UI["AVT Studio 面板 (分镜审片 / 单镜重拍 / 实时余额护栏 / 成片播放导出)"]
```

---

## Proposed Changes

以下所有新增代码均位于工作区 `/Users/a1/Desktop/work/gvp`（安装目标 `~/.gemini/config/plugins/avt`），完全对齐 [colab-gpu](file:///Users/a1/.gemini/config/plugins/colab-gpu/plugin.json) 的工程标准（Python `>=3.12` + `mcp>=1.9.0` + `esbuild` 单文件 `@modelcontextprotocol/ext-apps` UI）。

### 1. 插件清单与启动脚本层（Plugin Manifest & Bootstrap）

#### [NEW] plugin.json
声明插件元数据：`name: "avt"`, `displayName: "Antigravity Video Studio"`, `logo: "assets/logo.svg"`, 以及覆盖三大赛道的 3 条精选 `suggestedPrompts`（遵守 Antigravity 卡片最多展示 3 条的最佳实践）。

#### [NEW] mcp_config.json
声明全局唯一的 MCP Server 名称 `avt`（加载后命名空间为 `avt_avt`），传入 `--data_dir=${PLUGIN_DATA}` 存储私密凭证、预算护栏配置及全局工程索引。

```json
{
  "mcpServers": {
    "avt": {
      "command": "bash",
      "args": [
        "${PLUGIN_ROOT}/bin/avt-server",
        "--data_dir=${PLUGIN_DATA}"
      ]
    }
  }
}
```

#### [NEW] bin/avt-server
优先调用 `${PLUGIN_ROOT}/server/.venv/bin/python`，若未预建虚拟环境则自动回退 `uv run --project "${PLUGIN_ROOT}/server"` 启动服务端并挂载 `--ui_html="${PLUGIN_ROOT}/ui/dist/app.html"`。

#### [NEW] install.sh
一键构建与本地安装脚本：执行 `npm install && npm run build` 打包单文件 UI，`uv sync` 安装 Python 依赖，检测本机 `ffmpeg`/`ffprobe`，并将插件同步/软链至 `~/.gemini/config/plugins/avt`，随后调用本地 Language Server `RefreshMcpServers` 热重载。

#### [NEW] assets/logo.svg
高对比度方形透明边距矢量图标（深浅色主题自适应，留足 10% 安全边距）。

---

### 2. 中转站客户端、双站鉴权与预算护栏层（`server/` 核心通信层）

#### [NEW] server/pyproject.toml
Python `>=3.12` 工程配置，依赖：
- `mcp>=1.9.0`（MCP Server 与 MCP App 资源协议）
- `httpx>=0.27.0`（异步调用 `api.aitoken.tools` / `cn-api.aitoken.tools` 及预签名流式上传下载）
- `pillow>=10.4.0`（首帧/参考图精确画幅裁切适配，确保满足 Seedance 2.5 `first_frame` 强制 `ratio="adaptive"` 及边长 `300..6000px` 校验；同时驱动纯代码高精度动态板书/营销卡片逐帧渲染）

#### [NEW] server/auth_store.py
负责双站凭证安全管理与浏览器一键回调授权：
- **双站自动路由**：
  - 国内站（`cn`）：Web `https://cn.aitoken.tools`，API `https://cn-api.aitoken.tools/v1`（CNY 结算，识别 `sk-cn-` 前缀自动切国内站）。
  - 国际站（`global`）：Web `https://aitoken.tools`，API `https://api.aitoken.tools/v1`（USD 结算，默认 `sk-` 前缀切国际站，亦支持手动指定）。
- **私密存储与脱敏**：API Key 以 `0600` 权限保存在 `${PLUGIN_DATA}/credentials.json`，所有返回给大模型的文本与日志经过 `redaction.py` 自动脱敏，绝不泄漏明文 Key。
- **Loopback 一键网页授权接收器**：内置与 `colab-gpu` 同构的临时 `127.0.0.1:<ephemeral_port>` 回调服务（带一次性随机 `state` 防伪校验与 10 分钟超时回收），随时可对接官网 `/cli-auth` 页面实现一键注册/登录自动落盘 Key。

#### [NEW] server/aitoken_client.py
完整封装 `aitoken.tools` / `cn.aitoken.tools` `/v1` 开放接口：
- **账户与目录**：`GET /v1/account/quota`（可用余额、冻结金额、Key 限额）、`GET /v1/models`（动态拉取当前 Key 可用的视频与图片模型能力表、分辨率、时长区间与实时单价，不硬编码死价格）。
- **素材上传与就绪轮询**：封装 `POST /v1/uploads` -> 预签名 `PUT`（含 `sha256` 校验）-> `POST /v1/uploads/{id}/complete` -> `POST /v1/assets`（或 `source_url` 导入），并自动轮询 `GET /v1/assets/{id}` 直至 `status == "available"`。内置本地文件 `sha256 -> asset_id` 缓存，**同一张定妆图/商品图在 45 分钟长课的 80 个镜头里只上传一次，后续镜头毫秒级复用 `asset_id`！**
- **图片生成（定妆图/分镜首帧）**：封装 `POST /v1/images/generations`（支持 `gpt-image-2.5-*`、`seedream-5.5` 等），将返回的 `b64_json` 解码落盘至工程 `assets/` 目录。
- **异步视频任务与幂等容错**：
  - 封装 `POST /v1/videos/generations`，自动按 `(project_id, shot_id, attempt)` 生成确定性 `Idempotency-Key`，杜绝网络抖动重复扣费。
  - 提交前按模型能力表自动前置校验：例如 Seedance 2.5 在 `first_frame` / `first_last_frame` 下自动设置 `ratio="adaptive"` 并将输入图预裁切为目标比例（`16:9` / `9:16` 等）；在全模态 `reference` 模式下校验 `reference_audio` 必带视觉参考图（`requires_visual_input`）。
  - 支持 `draft=true`（先跑 480p 低价样片）及 `draft_task_id`（确认样片后原种子直升 1080p 成片）、`max_budget` 单任务硬顶、`allow_fallback` / `fallback_models` 跨模型兜底。
  - 退避轮询 `GET /v1/videos/generations/{id}`（正确识别 `phase="submitting"` 展示态，遇 `429` 按 `Retry-After` 退避），成功后自动将 `video_url` 与 `last_frame_url` 下载持久化到本地工程目录（防止 24h 签名链接过期）。
- **去字幕辅助**：封装 `POST /api/v1/tools/erase-video-subtitle` 供需要擦除画面原生误出文字时按需调用。

#### [NEW] server/budget_guard.py
对标 `colab-gpu` 的 `guardrails.py`，提供费用护栏：
- `min_balance_floor`：账户保底余额水位（例如保留 ¥20 / \$5，低于水位自动暂停批量任务队列）。
- `default_project_budget`：单个视频工程最高预算上限（实时累计已结算 `charged_amount` + 在途冻结 `reserved_amount`）。
- 提交批量镜头前输出精确的**预估费用区间报表**，45 分钟长课强制支持“先跑第 1 章 / 样片试拍，确认后再放行后续章节”。

---

### 3. 弹性工程引擎、纯代码动效渲染器与 FFmpeg 母带管线（`server/` 制片核心）

#### [NEW] server/project_engine.py
支撑 **15 秒短片到 45 分钟多章节大课**的持久化工程状态机（默认保存在用户当前工作区 `./avt-projects/<slug>/project.json`，同时在 `${PLUGIN_DATA}` 维护最近工程索引）：
- **三级结构**：`Project`（全局画幅、分辨率档位、角色/商品锚点资产池 `anchors`、音色配置、预算上限） -> `Chapter[]`（章节，短片仅 1 章，45 分钟课可分 5–10 章） -> `Shot[]`（镜头单元）。
- **两种镜头引擎（`shot.kind`）无缝混排**：
  1. `"ai_video"`：走 `aitoken.tools` 视频模型生成（支持 `text_to_video`、`first_frame`、`first_last_frame`、`reference` 全模态，以及 `chain_from_previous_last_frame=True` 自动取上一镜 `last_frame_url` 无缝续接连续 CG 动作）。
  2. `"motion_card"`：**纯代码程序化高清动效镜头**（零 API 费用、100% 文字公式精准）。
- **断点续传与并发池调度**：支持可配置并发度（如 3–5 路并发轮询），中途断网、关闭 IDE 或余额不足暂停后，重新运行自动跳过已 `succeeded` 且本地文件完好的镜头，仅补跑未完成镜头；支持任意单镜头单独重拍（`reroll_shot`）或样片转正（`upgrade_draft_shot`）。

#### [NEW] server/motion_renderer.py
内置基于 Python `Pillow` 矢量抗锯齿排版 + `FFmpeg` 60fps 帧流管道的**纯代码动效渲染器**（匹配中文字体如 PingFang SC / Hiragino Sans GB，零浏览器依赖、秒级渲染 1080p/4K MP4）：
- **教育赛道模板库**：
  - `formula_steps`：数学/物理公式与竖式分步高亮推导动效（逐行浮现 + 重点变色框选，配合语音节奏出现）；
  - `concept_diagram`：对比卡片、思维导图节点展开、图文并茂板书（支持嵌入定妆卡通老师小窗角标或示意图 + 平滑缩放动效）；
  - `quiz_recap`：课堂互动提问倒计时卡与核心口诀总结卡。
- **商品带货赛道模板库**：
  - `spec_callout`：实物图居中流光放大 + 3~4 条核心卖点胶囊标签弹性飞入；
  - `price_cta`：原价划线 vs 到手价高冲击力排版 + 促销利益点片尾收尾卡。
- **游戏 CG 赛道模板库**：
  - `cinematic_title`：电影级宽银幕黑幕章节字卡（微粒光效渐显渐隐）、Boss 登场名牌条、RPG 过场对话黑边字幕遮罩。

#### [NEW] server/composer.py
基于本机 `ffmpeg` / `ffprobe` 的专业级自动剪辑与母带合成管线：
- **规格归一化**：将混排的 AI 视频片段（如 24fps）与纯代码动效片段统一帧率、分辨率、像素格式（`yuv420p`）与采样率（`48kHz` 双声道）。
- **音轨处理**：支持保留模型原生音轨、替换为外部克隆配音音轨（自动对齐镜头时长或平滑补静音/微调语速）、挂载全局轻背景音乐（自动人声闪避 sidechain/volume ducking）及 EBU R128 响度均衡（`loudnorm`，彻底解决多段视频声音忽大忽小）。
- **精准 ASS 中文字幕压制**：自动根据每个镜头的台词与实际时长生成高可读性描边 ASS 字幕文件（支持竖屏 9:16 安全区避让抖音底部文案栏、横屏 16:9 底部居中字幕），烧录进成片并同步导出独立 `.srt` 字幕文件（方便老师上传 B站/慕课或商家二次投放）。
- **章节级增量秒拼**：45 分钟长课先按 `Chapter` 合成章节片，修改某 1 个镜头时只需重拼所属章节，再用 FFmpeg `concat` 无损流拷贝秒级合并总片，并自动写入 MP4 章节书签（Chapters Metadata）。

#### [NEW] server/media_daemon.py
解决 Antigravity MCP App 隔离 Iframe 无法直接播放本地 `file://` 视频、且 JSON-RPC `CallToolResult` 受 1 MiB 上限约束的核心基础设施：
- 启动严格绑定在 `127.0.0.1:<port>` 的本地受控媒体与高速上传守护线程（带随机一次性会话路径令牌 `/s/<session_token>/...`，并在 MCP 资源 `_meta.ui.csp` 的 `resourceDomains` 与 `connectDomains` 动态声明该本地源）。
- **流式秒播（`HTTP 206 Partial Content`）**：完整支持 `Range: bytes=...` 请求，使百兆级 1080p/4K 成片与 45 分钟多章节长课在面板内可任意拖动进度条零卡顿播放。
- **拖拽直传（Multipart Direct Upload）**：允许用户在面板内直接从桌面拖入 20 MB 商品高清原图、参考视频或 10 秒老师录音，毫秒级直写本地工程 `assets/` 目录并计算 `sha256`。
- **系统级文件交互**：支撑 `Reveal in Finder`（macOS `open -R` 选中成片）、一键另存至桌面/`~/Downloads` 及常驻 IP 资产库（`${PLUGIN_DATA}/ip_library/`）持久化读写。

#### [NEW] server/colab_voice_bridge.py
生成供 `/colab-gpu` 执行的标准化零样本语音克隆脚本模板（支持 CosyVoice 2 / IndexTTS-2 自动环境缓存与批量台词合成，输出每句独立 `.wav` + 精确时长清单 JSON），使 Agent 可通过现有的 `colab_start_gpu`（带 `fallback_accelerators=["T4", "L4", "A100", "G4"]`）+ `colab_bg_start` + `colab_files` 全自动完成专属音色配音并回传给 `avt` 工程。

#### [NEW] server/avt_server.py
注册 MCP 资源 `ui://avt/app.html` 及以下工具集：
- **面板与账号工具（Model + UI）**：
  - `open_video_studio`（`PANE_UI`：同时注册右侧栏 `aux_pane` 与左侧全局栏 `global` 入口，展示余额、模型目录与当前工程分镜台）
  - `avt_status`（查询双站连接状态、实时可用/冻结余额、预算护栏、本机 FFmpeg 状态及活跃工程摘要）
  - `avt_login`（`INLINE_UI`：启动浏览器一键回调授权或打开私密 Key 配置卡片）
  - `avt_guardrails`（配置账户保底余额、单工程预算上限）
- **制片全流程工具（Model Visible）**：
  - `avt_create_project`（创建或更新三赛道结构化视频工程：写入章节、AI 视频分镜与纯代码动效分镜，返回完整预算预估明细）
  - `avt_prepare_anchor`（上传本地商品图/立绘/参考音频至 `/v1/assets`，或调用 `/v1/images/generations` 生成角色定妆图/首帧图并自动裁切对齐画幅）
  - `avt_render_motion_shot`（本地即时渲染纯代码动态板书/营销卡/CG字幕卡并输出预览）
  - `avt_run_shots`（按指定镜头列表、章节或全片提交并轮询视频生成任务；支持 `pilot_only=True` 首章/首镜试拍、支持 `draft=True` 480p 样片模式、支持断点续跑）
  - `avt_upgrade_draft`（将已确认满意的 Seedance 2.5 480p 样片通过 `draft_task_id` 无损直升 1080p 成片）
  - `avt_compose_video`（调用 FFmpeg 完成转场拼接、音轨混音均衡、精准 ASS 字幕烧录与章节书签打包，输出最终 `.mp4` 与 `.srt`）
  - `avt_colab_voice_script`（当用户开启专属音色克隆时，输出一键在 `colab-gpu` 上批量合成该工程全部台词配音的受控脚本与回传绑定指令）
- **面板私有交互工具（`APP_ONLY`，对大模型隐藏，保护密钥与高频 UI 操作）**：
  - `app_save_api_key`、`app_switch_station`、`app_start_browser_auth`、`app_poll_browser_auth`、`app_logout`
  - `app_refresh_studio`、`app_reroll_shot`、`app_upgrade_draft_shot`、`app_compose_project`、`app_update_guardrails`

---

### 4. 商业级可视化导演工作台 UI（Commercial Studio UI & Media UX）

![AVT Studio 商业版三栏导演工作台设计预览](/Users/a1/.gemini/antigravity/brain/0f69c7e0-bb07-486f-bb64-91be13ba43e4/avt_studio_ui_preview.png)

#### [NEW] ui/package.json
#### [NEW] ui/build.mjs
#### [NEW] ui/src/types.ts
#### [NEW] ui/src/components/StageMonitor.tsx
#### [NEW] ui/src/components/StoryboardDeck.tsx
#### [NEW] ui/src/components/PromptInspector.tsx
#### [NEW] ui/src/components/AssetVault.tsx
#### [NEW] ui/src/app.tsx

面向商业级产品交付标准，彻底告别 `colab-gpu` 式的“全量 `innerHTML` 字符串重绘表单”，采用 **`Preact` 虚拟 DOM + `@modelcontextprotocol/ext-apps` + `esbuild` 单文件打包**（产物 `ui/dist/app.html` 约 75 KB，兼容影视级暗黑流光主视觉与亮色高雅白双主题），实现后台高频轮询时**正在播放的视频不断流不闪烁、正在输入的提示词不丢光标、滚动条不乱跳**。

围绕用户最关心的**「界面质感、视频展示、保存导出、提示词精修、素材管理」**五大商业维度深度设计如下：

1. **三端自适应商业布局（一套 UI 智能适配三种入口）**：
   - **全屏导演主工作台（左侧栏 `global` 打开，宽屏 ≥ 960px）**：对标 Runway Studio / Final Cut 的经典三栏式工作台——左栏「全模态资产与交付箱」+ 中央「剧院主监视器 + 章节故事板轨道」+ 右栏「镜头五维提示词与台词精修台」。
   - **对话伴随分屏栏（右侧 `aux_pane` 打开，窄屏 380–560px）**：用户在左侧与大模型讨论剧本时，右侧自动折叠为紧凑流式布局（顶部固定主监视器与实时余额护栏，下方切换分镜流 / 素材箱 / 交付箱），大模型改一版分镜右侧实时同步变化。
   - **对话流内嵌成片卡（`inline`）**：单镜试拍或全片合成完毕时，直接在聊天气泡内嵌精美播放器卡片（支持一键升 1080p 与一键存桌面）。

2. **视频展示与审片交互（好看、好审、不丢任何一次抽卡）**：
   - **自适应画幅监视器与平台安全框**：播放器根据项目比例自动切换 `9:16`（竖屏带货，内置**抖音/小红书底部文案与右侧图标遮挡安全框**开关，直观检查字幕位置）、`16:9`（横屏网课）与 `21:9`（电影宽银幕 CG）。
   - **未合成前「全片无缝连播 + 软字幕实时预览」**：无需等待最终 FFmpeg 压制，点击「▶ 全片无缝连播预览」即可按章节顺序串播已就绪的 AI 视频与纯代码动效板书，并实时叠加 WebVTT 预览字幕与配音。
   - **分镜故事板卡片流（Storyboard Deck）**：支持鼠标悬停卡片自动静音微速预览（Hover Scrubbing）；清晰展示镜头类型徽标（`AI视频` / `AI样片` / `代码板书`）、实时渲染进度与单镜精确扣费（如 `¥0.38`）。
   - **单镜头多版本抽卡留存（Takes 历史抽屉）**：局部重拍某镜时**绝不覆盖删除旧视频**，自动存为 `Take 1`、`Take 2`……用户花钱生成的每一版全部保留，随时一键切回任意历史 Take 设为“★ 当前选用”，或点击「✨ 480p样片满意 → 无损直升1080p」。

3. **视频保存、永久防过期归档与多规格商业交付（绝不丢片、拿来即发）**：
   - **后台自动双落盘（消灭上游 24h 签名链接过期痛点）**：中转站上游链接过期后无法重下；`avt-server` 在每个镜头 `succeeded` 瞬间自动将原片 `.mp4` 与 `last_frame_url` 静默下载至本地工程 `./avt-projects/<项目>/takes/`，即便数月后断网打开历史工程依然秒播。
   - **商业交付导出中心（Export & Delivery Drawer）**：
     - **三种交付规格一键勾选**：① `含字幕直发成片.mp4`（已压制描边 ASS 字幕与响度均衡，直接发微信群/抖音）；② `纯净无字幕母片.mp4 + 外挂字幕.srt`（供老师传 B站/慕课防挡弹幕、商家多语种投流、游戏进 Unity/UE 引擎挂载字幕）；③ `分章节独立视频包`（45 分钟网课自动按章节导出分集 MP4 + 带章节书签的总集 MP4）。
     - **一键直达桌面与 Finder**：支持一键另存至桌面 / `~/Downloads`（自动规范中文命名），以及一键 **「Finder 定位 ↗」**（高亮选中文件方便直接拖拽发送）和侧栏预览。

4. **五维结构化提示词与“音画字三合一”精修台（普通人看得懂、高手改得准）**：
   - **双视图切换**：「卡片胶囊视图（面向普通家长/商家）」 ↔ 「完整 Prompt 源码视图（面向专业导演，支持直接改原文与历史对比）」。
   - **五维模块化编辑**：
     1. **参考资产绑定**：直观显示锁定的主角定妆图、商品实物图与专属克隆音色胶囊；
     2. **物理动作演变**：大白话填写画面主体动作过程；
     3. **画风与景别胶囊**：内置三赛道高频风格胶囊（`皮克斯3D`、`吉卜力水彩`、`商业微距流光`、`UE5暗黑写实` 等）与运镜景别一键切换；
     4. **口播台词与精准字幕框（音画字联动核心）**：修改此处台词，**同时自动联动更新 Seedance 配音脚本 / Colab 克隆配音文本 与 本地 FFmpeg 最终压制的 ASS 中文字幕**，改一处三端同步，彻底杜绝配音与字幕对不上的返工；
     5. **防废片护栏锁**：默认锁定开启「🚫 禁止画面原生乱码字/水印」与环境音效开关。
   - **一键挂载回对话局部改镜**：点击「💬 挂载到对话让 AI 改镜」，通过 `app.updateModelContext` 将该镜完整结构化上下文塞回聊天输入框，说一句大白话即可让大模型精准重修该镜。

5. **全模态素材中心与跨项目常驻 IP 资产库（Asset Vault）**：
   - **面板内直接拖拽上传**：支持从桌面直接拖入高清商品 PNG、游戏原画、课本截图或 5~10 秒老师录音，实时显示 `/v1/assets` 云端同步状态（`本地草稿` → `同步中` → `✓ asset_xxx 就绪`）与 `SHA256` 去重复用标识。
   - **首帧比例智能安全裁切器**：针对 Seedance 2.5 首帧强制 `ratio="adaptive"` 规则，上传任意比例图片时提供 `16:9` / `9:16` 可视化取景框（可选「居中智能裁切」或「毛玻璃背景留白填充」），防止商品边缘或人物头顶被意外裁掉。
   - **全局常驻 IP 资产库（`${PLUGIN_DATA}/ip_library/`）**：支持将满意的老师卡通形象、专属克隆音色、品牌 Logo 与主推商品收藏为**常驻 IP**，以后新建任何课程或广告一键调用，实现整套系列课程或品牌矩阵 100% 形象与声音统一。
   - **三赛道开箱模板画廊**：空状态内置精美场景模板卡（「60秒趣味讲题」「15秒痛点带货」「宽银幕Boss登场CG」「45分钟分章网课」），点击即带入成熟分镜骨架。

---

### 5. 三赛道金牌导演方法论 Skill（`skills/avt/SKILL.md` 及赛道参考手册）

#### [NEW] skills/avt/SKILL.md
#### [NEW] skills/avt/references/track-education.md
#### [NEW] skills/avt/references/track-ecommerce.md
#### [NEW] skills/avt/references/track-game-cg.md
将“如何少花钱、零抽卡做出顶级成片”沉淀为结构化导演工作流规范，约束宿主大模型（Gemini / Claude）严格按五步执行：
1. **强制前置沟通（严禁未沟通直接扣费调生成接口）**：
   - **教育教学**：确认孩子年龄/学段 → 设计生活化故事比喻（例如用“小动物排队抬脚”讲鸡兔同笼）→ 规划哪些镜头用 **Seedance 趣味动画演绎**、哪些推导步骤用 **`motion_card` 纯代码高精度板书** → 确定时长（30 秒速懂 vs 45 分钟分章大课）与画风（皮克斯 3D、绘本水彩、扁平科普等）+ 预估总花费，请用户拍板。
   - **商品带货**：提炼核心痛点与唯一购买理由 → 设计「前 3 秒强钩子 + 核心卖点实物演示 + 信任背书/参数卡 + 价格促销 CTA」脚本 → 引导用户提供真实商品图作为锚点。
   - **游戏 CG**：明确世界观调性、画幅（`21:9` 宽银幕或 `16:9`）、情绪曲线（蓄力 → 爆发 → 余韵）与音效配乐提示词规范，确定是否启用 `last_frame_url` 连续镜头串联。
2. **提示词工程铁律（决定成片细节成败）**：
   - 内置针对 Seedance 2.5 / 2.0 / Wan 3.0 优化的五维提示词公式：**「主体特征锚定 + 具体物理动作演变 + 景别与简洁镜头运动 + 光影材质氛围 + 原生音频脚本（明确人物语气台词与环境音效，且显式声明画面干净无内嵌字幕/水印）」**。
3. **定妆先行（双生图通道择优）**：无现成图时，优先用宿主内置生图或 `avt_prepare_anchor` 生成角色/场景定妆图给用户过目，锁死视觉一致性后再跑视频。
4. **样片试拍与长片分章推进**：商业带货/CG 默认用 `seedance-2.5` `draft=True` 先出几毛钱 480p 样片；多章节长课先跑第 1 章试拍，用户满意后再批量并发跑完全片。
5. **可选联动 `/colab-gpu` 语音克隆指引**：当用户提出用本人/老师声音配音时，按检测结果引导调用 `colab-gpu`（自动复用现成 GPU 或按 `T4 -> L4 -> A100 -> G4` 回退）跑零样本语音克隆。

---

### 6. （待你单独授权后再实施）`aitokenexchange` 官网一键授权回调页设计

> [!NOTE]
> 以下为你在问答中选定的「复刻 `colab-gpu` 浏览器一键授权回调」在 `aitokenexchange` 侧的配套最小化设计。**本阶段仅作方案备案，未获你授权绝不修改 `aitokenexchange`。**

- **完全复用现有后端接口，零数据库迁移**：
  - 在 `apps/web` 新增单个前端路由 `/cli-auth?port=<1024..65535>&state=<token>&client=avt`。
  - 未登录访问时自动跳转 `/register?next=...` 或 `/login?next=...`（完整保留线上现有的 `pow` / Turnstile 防刷保护、DirectMail 邮箱验证码注册与 2FA 校验）。
  - 登录后展示简洁授权确认卡：「允许 **Antigravity Video Studio** 创建一把专用 API Key 并连接您的账号？」
  - 用户点击「确认授权」后，前端直接调用同源现成接口 `POST /portal/keys`（创建名为 `Antigravity Video Studio` 的 Key），拿到一次性 `secret` 后通过本地表单 POST 回传至 `http://127.0.0.1:<port>/callback`（校验 `port` 为本机合法高端口且必须经用户显式点击按钮，杜绝静默重定向风险），插件收到后立即写入本地 `0600` 凭证并显示账号余额。

---

## Verification Plan

### Automated Tests
在 `/Users/a1/Desktop/work/gvp` 内编写完整的单元与集成测试套件（使用 `pytest` 与 Node 构建校验，全部对接本地 Mock Server，**零真实额度消耗**）：
1. **UI 单文件构建与体积校验**：
   ```bash
   cd /Users/a1/Desktop/work/gvp/ui && npm test && npm run build
   ```
   验证 `ui/dist/app.html` 成功内联所有 JS/CSS 且体积远小于 10 MiB 限制。
2. **服务端核心模块自动化测试**：
   ```bash
   cd /Users/a1/Desktop/work/gvp/server && uv run pytest -v
   ```
   覆盖以下测试点：
   - **双站路由与密钥脱敏**：`sk-cn-*` 自动路由 `cn-api.aitoken.tools`、`sk-*` 路由 `api.aitoken.tools`，`0600` 文件权限与日志脱敏验证，Loopback 授权回调 `state` 校验。
   - **Seedance 参数自适应与防错**：`first_frame` 模式自动将输入图裁切为目标比例并设 `ratio="adaptive"`；`sha256 -> asset_id` 跨镜头去重缓存；`draft=true` 与 `draft_task_id` 请求体构造。
   - **纯代码动效渲染器（`motion_renderer.py`）**：实测生成 1080p 60fps 的教学公式推导卡、商品价格卖点卡、游戏 CG 章节字卡 `.mp4`，用 `ffprobe` 校验分辨率、帧率、时长与编码格式。
   - **弹性工程断点续传与 FFmpeg 合成（`composer.py`）**：模拟一个含 2 段 AI 视频 + 2 段纯代码动效 + ASS 中文字幕的多章节工程，验证中断恢复、单镜头替换重拼、响度均衡及最终 `.mp4` + `.srt` 产物完整性。
3. **Antigravity 插件注册与健康检查**：
   运行 `./install.sh` 后，通过 Language Server `GetAllPlugins` RPC 验证插件 `avt`、技能 `avt` 及 MCP 服务 `avt_avt` 正常加载识别。

### Manual Verification
1. 在 Antigravity 侧栏或通过 `/avt` 打开 **Antigravity Video Studio** 面板，验证深浅色主题自适应、国内/国际站切换、私密保存 API Key 后实时显示账户可用余额与模型列表。
2. 用真实场景走通一次端到端体验：例如输入一个小学数学知识点（如“鸡兔同笼”），验证 Agent 先沟通趣味教学脚本与预算 → 生成卡通老师定妆图 + 纯代码公式板书预览 → 试拍样片确认 → 自动合成带精准中文字幕的最终动画短片。
