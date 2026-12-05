# Antigravity Video Studio (`avt`)

<p align="center">
  <img src="assets/logo.svg" alt="Antigravity Video Studio Logo" width="88" height="88" />
</p>

<p align="center">
  <strong>商业级 AI 短视频与精品动画网课制作 MCP App 插件 · Commercial AI Video &amp; Course Production Studio for Google Antigravity</strong>
</p>

<p align="center">
  <a href="#中文文档">中文文档</a> ·
  <a href="#english-documentation">English Documentation</a> ·
  <a href="docs/DEEP_AUDIT_REPORT.md">Deep Audit Report</a> ·
  <a href="docs/AITOKEN_API_UPGRADE_SPEC.md">aitoken API Upgrade Spec</a> ·
  <a href="LICENSE">MIT License</a>
</p>

<p align="center">
  <img src="docs/avt_studio_ui_preview.png" alt="Antigravity Video Studio Commercial 3-Column Workbench Preview" width="100%" />
</p>

---

<a id="中文文档"></a>
## 中文文档

**Antigravity Video Studio (`/avt`)** 是一款为普通创作者、教师、电商商家与独立游戏开发者打造的**低门槛、零废片、长短通吃**视频制作 MCP App 插件，原生对接 **`cn.aitoken.tools`（国内站 CNY）** 与 **`aitoken.tools`（国际站 USD）** 多模态视频网关。

> **核心理念**：前期靠三赛道导演 Skill 与视觉锚定把抽卡浪费压到趋近于零；中期靠弹性工程状态机、`480p 样片 → 1080p 原种子直升` 与预算护栏严控开销；后期靠 60fps 纯代码矢量动效与本地 FFmpeg 自动完成专业级母带合成。

### 核心亮点

- **三大商业黄金赛道（15 秒短片到 45 分钟多章节网课）**
  1. **教育教学与精品网课**：Seedance 情景动画 + 纯代码 60fps 零误差公式板书 / 思维图谱 / 随堂测验混排，支持 45 分钟多章节增量秒拼与 MP4 章节书签。
  2. **商品、带货与信息流广告**：真实商品图锚定 + `9:16` 抖音/小红书安全框可视化检查 + 480p 样片先验 + 卖点胶囊卡与价格 CTA 卡。
  3. **游戏 CG 与过场动画**：`21:9` 电影宽银幕 + 跨镜头 `last_frame_url` 尾帧无缝续接 + 电影黑边烫金章节字卡。
- **双站自动路由 & 全链路密钥脱敏**：自动识别 `sk-cn-`（国内站 CNY）与 `sk-`（国际站 USD），本地 `0600` 权限存储，内置 `127.0.0.1` 随机 `state` 防伪一键回调接收器，日志与模型上下文全程脱敏绝不泄漏明文密钥。
- **防抽卡、$0 预演与预算护栏**：
  - **`$0` Animatic 零成本粗剪预演（`avt_preview_animatic`）**：调用付费模型前，用纯代码动态分镜卡 + 已上传参考帧（Ken Burns 动效）+ 字幕 + BGM 秒级合成 `$0.00` 预演片先审节奏再花钱；
  - **开拍前自动校验器（`avt_validate_storyboard`）** 与 **一键环境体检（`avt_doctor`）**：提前拦截时长越界、参考音频缺视觉锚点、画幅失配与超预算风险，全链路结构化自愈错误让 AI 1 轮自动纠错；
  - `SHA256 -> asset_id` 本地去重缓存，同一张定妆图/商品图跨 80 个镜头只上传一次；
  - Seedance 2.5 首帧自动安全裁切（工作台支持「居中智能裁切 vs 毛玻璃填充」并排对比）并自动设置 `ratio="adaptive"`；
  - `min_balance_floor` 账户保底余额水位、单工程预算上限、多章节首章试拍门禁、**全工程成本账本（Cost Ledger）**；
  - 单镜重拍自动留存 **Takes 多版本抽卡历史**，支持星标锁定、并排对比、一键提取尾帧续接下一镜与原种子直升 `1080p`。
- **7 套纯代码 60fps 高清动效模板（¥0.00 免费、零错别字）**：基于 Pillow + FFmpeg 管道实时渲染 `formula_steps`、`concept_diagram`、`quiz_recap`、`spec_callout`、`price_cta`、`cinematic_title` 与 `animatic_card`，支持中英文混排防拆词换行与跨平台中文字体自动探测。
- **商业级三栏可视化导演工作台（Preact + `@modelcontextprotocol/ext-apps`）**：暗黑流光 / 亮色高雅白双主题切换，自适应 `global` 宽屏三栏、`aux_pane` 窄屏伴随栏与 `inline` 成片卡；支持拖拽/上下移重排镜头、多平台安全区辅助线、一键抽高清封面、键盘快捷键（`Space`/`←`/`→`/`G`）、Doctor 体检与账本弹窗；后台由 `127.0.0.1` 随机会话令牌 `media_daemon` 提供 **HTTP 206 Range 百兆成片拖动秒播**、带进度条拖拽直传与常驻 IP 资产库。
- **FFmpeg 专业母带与多平台一键交付**：自动规格/VFR/SAR/无音轨静音补全归一化、BGM 人声闪避、EBU R128 响度均衡、长字幕自动分页与 ASS 压制 + 外挂 `.srt` & `.vtt` 双字幕 + 自动高清封面 `cover.jpg` + 四大平台一键预设（`douyin_9x16` / `bilibili_16x9` / `cinema_21x9` / `square_1x1`），所有成片原子落盘永久防过期。
- **可选 `/colab-gpu` 零样本语音克隆联动**：需要克隆本人/老师专属音色或 45 分钟长课锁死统一音色时，一键生成 CosyVoice 2 / IndexTTS-2 批量合成脚本（自动复用现成 GPU 或按 `T4 -> L4 -> A100 -> G4` 回退）并回传绑定工程。

### 系统架构

```mermaid
flowchart TD
    User["用户需求 (趣味讲题 / 商品带货 / 游戏CG / 45分钟网课)"] --> Skill["AVT 导演 Skill (三赛道编剧方法论)"]
    Skill --> Align["Step 1: 深度策划、预算预估与用户拍板"]
    Align --> Anchor["Step 2: 零抽卡视觉锚定与配音准备"]

    subgraph AnchorStage["防抽卡资产锁定层"]
        A1["实物图/立绘上传 (/v1/uploads -> /v1/assets + SHA256去重)"]
        A2["无图生成定妆图/首帧 (/v1/images/generations + 安全裁切)"]
        A3["可选: /colab-gpu 零样本语音克隆 (CosyVoice 2 / IndexTTS-2)"]
    end

    Anchor --> A1 & A2 & A3
    A1 & A2 & A3 --> Engine["Step 3: 弹性工程引擎 (Project -> Chapters -> Shots + Takes历史)"]

    subgraph RenderEngine["双擎混排渲染层"]
        ShotAI["AI 视频镜头 (Seedance 2.5 / 2.0 / Flash / Wan 3.0)"]
        ShotDraft["480p draft=true 样片确认 -> draft_task_id 无损直升 1080p"]
        ShotCode["纯代码 60fps 动效卡 (6大模板 · ¥0.00 · 100% 精准文字公式)"]
    end

    Engine --> ShotAI & ShotCode
    ShotAI --> ShotDraft
    ShotDraft & ShotCode --> Post["Step 4: FFmpeg 母带合成 (EBU R128 + ASS/SRT + 章节增量秒拼 + 3种交付包)"]
    Post --> UI["AVT Studio 商业三栏工作台 (HTTP 206 秒播 / 五维精修 / 常驻IP库)"]
```

### 一键安装

前置环境：macOS / Linux、`Python >= 3.12` (`uv`)、`Node.js >= 20`、`FFmpeg / FFprobe`。

```bash
# 1. 安装依赖（macOS Homebrew 示例）
brew install uv ffmpeg node

# 2. 克隆仓库并一键构建安装至 ~/.gemini/config/plugins/avt
git clone https://github.com/paulalsop/antigravity-video-studio.git
cd antigravity-video-studio
./install.sh
```

安装完成后，在 Antigravity 侧栏打开 **Antigravity Video Studio** 面板或直接输入 `/avt` 即可使用！

### 三赛道快速上手提示词

- **教育精品课**：`打开 Antigravity Video Studio 面板，帮三年级孩子做一条 60 秒《鸡兔同笼》趣味动画讲解视频（AI 情景动画 + 纯代码分步公式板书）`
- **商品带货广告**：`用我的商品实物图制作一条 15 秒竖屏 9:16 抖音带货爆款广告（先跑 480p 样片确认再升 1080p + 卖点参数与价格 CTA 卡）`
- **游戏 CG 过场**：`策划并制作一段 21:9 电影宽银幕暗黑奇幻 Boss 登场游戏 CG 过场动画（跨镜尾帧续接 + 电影黑边章节字卡）`

### 本地开发与全量自动化测试（零真实额度消耗）

```bash
# 构建并校验单文件商业工作台 UI (ui/dist/app.html)
cd ui
npm install
npm run typecheck
npm run build
npm test

# 同步 Python 依赖并运行全量 Mock + 真实 Pillow/FFmpeg/ffprobe 单元测试
cd ../server
uv sync
uv run pytest -v
```

---

<a id="english-documentation"></a>
## English Documentation

**Antigravity Video Studio (`avt`)** is an open-source commercial MCP App plugin for **Google Antigravity** designed for zero-waste AI short-video and multi-chapter course production, connected to **`aitoken.tools` (Global USD)** and **`cn.aitoken.tools` (China CNY)**.

### Key Capabilities

- **Three Commercial Verticals (15s Ads to 45-Minute Multi-Chapter Courses)**:
  - **Education & Animated Courses**: Mix Seedance character storytelling with zero-cost, 100% accurate 60fps pure-code formula derivations, concept diagrams, and interactive quizzes.
  - **Product & E-Commerce Ads**: Anchor real product photos with smart `16:9`/`9:16` crop or frosted blur-pad, preview Douyin/Xiaohongshu safe zones, shoot low-cost `480p` drafts first, then upgrade winning shots to `1080p` via `draft_task_id`.
  - **Game CG & Cutscenes**: `21:9` widescreen letterboxing, seamless shot-to-shot `last_frame_url` chaining, and clean master + `.srt` output ready for Unity/Unreal Engine.
- **Dual-Station Routing & Strict Secret Redaction**: Auto-routes `sk-cn-*` to `cn-api.aitoken.tools/v1` and `sk-*` to `api.aitoken.tools/v1`, stores credentials with `0600` permissions, supports a `127.0.0.1` loopback `/cli-auth` callback receiver with CSRF `state` verification and TTL expiry, and scrubs all secrets from logs and tool responses.
- **Zero-Waste Production Engine**: `Project -> Chapter[] -> Shot[]` resumable state machine, deterministic `Idempotency-Key`, `SHA256 -> asset_id` deduplication cache, preserved multi-version **Takes** history, account balance floor & single-project budget cap, and mandatory Chapter-1 pilot gate for long courses.
- **Commercial 3-Column Studio UI**: Built with **Preact + `@modelcontextprotocol/ext-apps` + `esbuild`** (~785 KB single-file `ui/dist/app.html`, well under the 10 MiB limit), Dark Cinema & Light Studio themes, HTTP 206 Range streaming via `127.0.0.1` token-gated `media_daemon`, drag-reorder timeline, Take star-locking & side-by-side comparison, multi-platform safe-zone guides, `avt_doctor` diagnostics, Cost Ledger modal, 5D structured prompt inspector, and persistent Global IP Asset Library.
- **FFmpeg Mastering & Multi-Platform Delivery**: VFR/SAR/audio-less clip normalization (`anullsrc`), BGM voice ducking, EBU R128 loudness normalization, auto-paginated CJK subtitles + external `.srt` & `.vtt`, auto HD `cover.jpg`, `$0` Animatic rough-cut preview, MP4 chapter bookmarks, and 1-click platform presets (`douyin_9x16`, `bilibili_16x9`, `cinema_21x9`, `square_1x1`).

### Repository Layout

```text
antigravity-video-studio/
├── plugin.json                 # Antigravity plugin manifest (avt)
├── mcp_config.json             # MCP stdio server definition (--data_dir=${PLUGIN_DATA})
├── bin/avt-server              # Portable launcher (prefers server/.venv, falls back to uv)
├── install.sh                  # One-click UI build + uv sync + plugin installation
├── assets/logo.svg             # Adaptive vector logo
├── skills/avt/                 # Master 3-track director Skill & vertical playbooks
├── server/                     # Python >=3.12 MCP Server, API client, renderer, FFmpeg composer, media daemon & pytest suite
└── ui/                         # Preact + @modelcontextprotocol/ext-apps single-file Studio UI
```

### Optional Website `/cli-auth` Integration

The plugin ships ready-to-use with private API Key entry inside the Studio panel (`0600` local storage) and a built-in `127.0.0.1` loopback OAuth callback server (`app_start_browser_auth` / `app_poll_browser_auth`). To enable one-click browser sign-in on `aitoken.tools` / `cn.aitoken.tools`, a minimal frontend route `/cli-auth?port=<port>&state=<token>&client=avt` can be added to the web portal (reusing existing `/portal/auth/*` and `POST /portal/keys`, zero backend schema migrations — see [docs/implementation_plan.md](docs/implementation_plan.md) Section 6).

## License

[MIT License](LICENSE) © 2026 paulalsop
