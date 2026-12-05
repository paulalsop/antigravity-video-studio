# Antigravity Video Studio (`avt`) 全仓深度审计与修复报告

- **审计版本**：`v0.1.0` → `v0.2.0`
- **审计范围**：`server/`（全量 10 个核心模块 + 单测）、`ui/`（Preact + TypeScript 三栏工作台）、`skills/avt/`（三赛道导演 Skill）、`bin/avt-server`、`install.sh`、`plugin.json`、`mcp_config.json`、`README.md`
- **审计标准**：商业开源旗舰级可靠性、安全最小权限、AI Agent 零摩擦工具调用、FFmpeg 跨平台极端边缘鲁棒性

---

## 一、核心审计发现与已修复清单

### 1. 安全与隐私漏洞修复（高危 → 全部闭环）

| 编号 | 严重度 | 位置 | 审计发现 | 已落盘修复方案 |
| :--- | :---: | :--- | :--- | :--- |
| **SEC-01** | **CRITICAL** | `server/media_daemon.py` (`/upload`) | 客户端提交的 `project_dir` 未做白名单校验就直接调用 `daemon.register_root(pdir)`，攻击者可借此将任意宿主目录（如 `~/.ssh`）加入可读白名单并写入文件。 | 严禁从请求输入动态扩展 `_allowed_roots`；`/upload` 强制校验 `project_dir` 必须已在受控白名单内，越权直接返回 `403 project_dir_not_allowed`。 |
| **SEC-02** | **HIGH** | `server/avt_server.py` (`app_bind_uploaded_anchor`) & `media_daemon.py` (`media_url_for`) | `media_url_for` 会隐式将 `p.parent` 注册进 `_allowed_roots`；若传入 `/etc/hosts`，会导致整个 `/etc` 被暴露为可读目录。 | `media_url_for` 仅将单个精确文件加入 `_allowed_files`，绝不放大父目录权限；`app_bind_uploaded_anchor` 严格校验源路径位于受控目录内并原子拷贝入 `project_dir/assets/`。 |
| **SEC-03** | **HIGH** | `server/media_daemon.py` (CORS & Token) | 存在 `Access-Control-Allow-Origin: *` 宽泛 CORS，且会话令牌采用 `startswith("/s/<token>")` 字符串前缀匹配，存在时序侧信道与前缀碰撞风险（`/s/<token>extra`）。 | 改用分段提取 + `hmac.compare_digest` 恒定时间比对；CORS 仅放行 `Origin: null`（沙箱 MCP App Iframe）、`127.0.0.1`/`localhost` 及 `antigravity://`/`vscode-webview://` 等宿主协议，拒绝任意外网 Origin（OPTIONS 返回 `403`）；全响应附加 `X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`、`CSP: default-src 'none'`。 |
| **SEC-04** | **HIGH** | `server/auth_store.py` (Loopback OAuth) | ① 回调未在锁内标记一次性消费，存在 150ms 窗口重放风险；② `_send_html` 直接拼接 `sess.error` 未做 HTML 转义（潜在反射型 XSS）；③ 缺少 `OPTIONS` 与白名单 CORS，浏览器前端 `fetch()` POST 回调会被拦截；④ `Content-Length` 未做异常与负数校验。 | ① 在 `RLock` 内强制 `sess.consumed` 一次性原子消费，重放直接返 `409 Conflict`；② 全部 HTML 输出经 `html.escape` 转义并附加 `Referrer-Policy: no-referrer`、strict CSP 及 `history.replaceState` 剥离 URL query；③ 仅对 `https://aitoken.tools`、`https://cn.aitoken.tools` 与本地环回放行 CORS；④ 严格校验 `0 <= Content-Length <= 65536`。 |
| **SEC-05** | **HIGH** | `server/redaction.py` & `aitoken_client.py` | ① `RedactingFilter` 仅脱敏 `msg`/`args`，未拦截 `record.exc_info`/`exc_text` 异常堆栈中的密钥；② `\bsk-cn-` 遇到下划线前缀（如 `key_sk-cn-...`）会漏匹配；③ 未覆盖 URL 查询参数 `?api_key=...&token=...`；④ `AiTokenError.payload` 未脱敏；⑤ 未覆盖 root / `httpx` logger。 | 新增 `RedactingFormatter` + `RedactingFilter` 堆栈预格式化脱敏；改用负向零宽断言 `(?<![A-Za-z0-9])`；新增 URL 查询串脱敏与 17 项敏感字典键；`AiTokenError.payload` 强制 `redact_obj`；日志脱敏自动挂载至 `avt`、root 与 `httpx` logger。 |
| **SEC-06** | **MEDIUM** | `server/media_daemon.py` (`/save-copy`, `/upload`) & `colab_voice_bridge.py` | 文件名清洗未拦截 `.` / `..` 及空字节 `\x00`，存在目录穿越风险。 | 新增统一 `_sanitize_filename`（剥离路径段、剔除 `\x00` 与前导点、校验目标文件 `parent == dest_root`）；`bind_voice_results_to_project` 校验 `wav_path.is_relative_to(base_dir)`。 |

---

### 2. 并发一致、原子持久化与异常恢复（高危 → 全部闭环）

| 编号 | 严重度 | 位置 | 审计发现 | 已落盘修复方案 |
| :--- | :---: | :--- | :--- | :--- |
| **CON-01** | **CRITICAL** | `server/project_engine.py` (`run_shots`) | 并发多镜执行时：① 多个协程共享同一 `available_balance` 快照且无锁校验，会同时突破 `min_balance_floor` 与 `budget_limit`；② `save_project` 未加锁且直接 `write_text` 覆盖写，易产生 JSON 截断损坏；③ 同一锚点会被并发重复上传多次。 | ① 引入 `budget_lock` + 可变 `balance_tracker` 在提交前串行原子扣减与回收预留额度；② 引入全仓统一原子写入 `atomic_write_json` / `atomic_write_text`（同目录临时文件 + `fsync` + `os.replace`）并加 `RLock`；③ `AiTokenClient.upload_and_register_asset` 新增按 `station:sha256` 粒度的 `asyncio.Lock` 防并发重复上传。 |
| **CON-02** | **HIGH** | `server/project_engine.py` (`execute_single_shot`, `upgrade_draft_shot`) | ① Python 3.12+ 中 `asyncio.CancelledError` 不被 `except Exception` 捕获，中断后镜头永久卡在 `running` 且 `reserved_amount` 泄漏无法清零；② `upgrade_draft_shot` 缺少异常捕获与状态回滚；③ 缺少主动取消任务入口。 | 全链路显式捕获 `asyncio.CancelledError`，释放冻结预算、重置状态为 `cancelled`、尝试调用上游取消接口并自动清理 `.tmp` 文件；`upgrade_draft_shot` 增加完整 `try/except` 事务保护；新增 `avt_cancel_run` / `app_cancel_run`。 |
| **CON-03** | **HIGH** | `server/aitoken_client.py`、`motion_renderer.py`、`composer.py` | 下载文件与 FFmpeg 渲染直接写入目标路径，网络断连或强杀后残留半成品文件会被断点续传误判为已完成；`composer.py` 多处使用 `read_bytes()/write_bytes()` 拷贝大视频，45 分钟课程可能直接触发 OOM。 | 全部下载（`.part.tmp`）、动效渲染（`.tmp.mp4`）、FFmpeg 合成输出均先写同目录临时文件再 `os.replace` 原子切换，异常时 `finally` 立即清理；文件拷贝全面改为流式 `atomic_copy_file`（`shutil.copy2` + `os.replace`）；新增 `cleanup_stale_tmp_files` 一键扫除残留。 |
| **CON-04** | **MEDIUM** | `server/project_engine.py` (`run_shots`, `create_or_update_project`) | ① 只要存在任意一个尾帧续接镜头，全工程都被强制降级为 `concurrency=1` 串行执行；② 更新已有工程分镜时若未传 `takes`，会意外清空已花钱生成的历史 Takes；③ 跨章节首镜 `app_reroll_shot` 找不到上一章尾镜。 | ① 改为依赖感知并发调度（`done_events` 仅让被续接镜头等待前置镜，其余独立镜头并发拉满）；② 相同 `shot_id` 自动保留历史 `takes` 与 `attempts`；③ 新增跨章节 `find_previous_shot`，并在 `local_last_frame_path` 缺失时自动调用 FFmpeg `extract_last_frame` 兜底。 |

---

### 3. FFmpeg / Pillow 跨平台极端边缘场景修复

| 编号 | 位置 | 审计发现 | 已落盘修复方案 |
| :--- | :--- | :--- | :--- |
| **FF-01** | `server/composer.py` (`normalize_clip`) | 缺少 `setsar=1` 与统一 `-video_track_timescale 90000`，异构分辨率/VFR 帧率/不同 `tbn` 的 AI 片段与 60fps 动效卡在 `concat -c copy` 时可能出现时间轴错乱或音画漂移；有音轨片段若音频短于视频会造成累计漂移。 | 统一滤镜 `setsar=1,fps={fps},format=yuv420p` + `-video_track_timescale 90000`；无音轨片段自动注入 `anullsrc` 48kHz 立体声静音轨 + `-t` + `-shortest`；有音轨片段加 `aresample=48000:async=1,aformat=fltp:48000:stereo,apad` 对齐时长。 |
| **FF-02** | `server/composer.py` (BGM 混音) | `aloop=loop=-1:size=2e+09` 在部分 FFmpeg 版本下因科学计数法与单声道 BGM 导致 `sidechaincompress` 失败或内存飙升。 | 改用零内存开销的输入级 `-stream_loop -1 -i <bgm>`，并在 `sidechaincompress` 前对主声道与 BGM 双路强制 `aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo`。 |
| **FF-03** | `server/composer.py` (字幕与 PNG 回退) | ① 长台词不分页，在竖屏 9:16 下极易溢出被截断；② 无 `libass` 时的 PNG Overlay 把 200 句字幕一次性作为 202 个 `-i` 输入传给 FFmpeg，45 分钟长课会直接爆文件描述符上限且 `_sub_pngs` 临时目录永不清理；③ 缺少 `.vtt` 输出；④ ASS 字体写死 `PingFang SC`，Linux/Windows 乱码。 | ① 新增 `paginate_subtitle_segments` 按标点与中英文视觉宽度自动分页并按字数比例分配起止时间；② PNG Overlay 改为每批 24 句分批叠加，并在 `finally` 中彻底清理 `_sub_pngs`；③ 同步输出 `.srt` + `.vtt` + `.ass`；④ 跨平台自动探测中文字体家族。 |
| **FF-04** | `server/motion_renderer.py` | ① `wrap_text` 按单字符换行会把英文单词（如 `Antigravity`）从中间拦腰折断；② 多处标题/公式直接绘制未做宽度自适应，超长文案会裁切出画面；③ 缺少 Windows 字体与 Linux `fc-match` 探测；④ `subprocess.Popen` 未以 `with` 上下文托管且未关闭 `stderr` 管道，在 `-W error` 下产生 `ResourceWarning` FD 泄漏。 | ① 升级为正则分词中英文混排换行（英文单词/数字不拆词）；② 新增 `fit_single_line` 自动微缩字号防裁切；③ 扩展 macOS/Linux/Windows + `fc-match :lang=zh` + `AVT_CJK_FONT` 环境变量全栈探测；④ 用 `with subprocess.Popen(...)` 并在 `finally` 显式关闭 `stdin`/`stderr` 根除 FD 泄漏。 |

---

### 4. AI Agent 调用流畅度与文档一致性修复

| 编号 | 位置 | 审计发现 | 已落盘修复方案 |
| :--- | :--- | :--- | :--- |
| **AI-01** | `colab_voice_bridge.py` & `skills/avt/SKILL.md` | ① `colab_voice_bridge.py` 指导 AI 调用不存在的 `avt_bind_cloned_voices` 工具；② `SKILL.md` 指导 AI 调用 UI 私有工具 `app_reroll_shot`，且 `avt_run_shots` 缺少 `force_reroll` 参数导致 AI 无法重拍已有镜头！ | 修正工具名引用为 `avt_colab_voice_script(bind_manifest_path=...)`；为 `avt_run_shots` 增加 `force_reroll` 与 `dry_run`；新增模型可见 `avt_update_shot`，确保 `SKILL.md` 与 `avt_server.py` 工具名/参数 100% 一致。 |
| **AI-02** | `server/avt_server.py` | ① `avt_create_project` 的 `chapters` Schema 仅写 `items: {type: object}`，AI 需盲猜字段名；② 错误仅返回裸字符串 `{"ok": false, "error": "..."}`，AI 无法判断可否重试或下一步动作；③ 工具返回值重复塞入全量脚本与冗余 `project` 占用大量上下文 Token。 | ① 补全所有工具嵌套 JSON Schema、枚举、范围与默认值；② 统一落地 `AVTError` 结构化自愈错误 `{ok, error_code, message, retryable, fix_hint, next_action}`；③ 精简模型返回值（`project_summary`，`avt_colab_voice_script` 默认落盘不塞 120 行源码入上下文），并补齐 `progress_pct / eta_sec / poll_after_sec / cost_estimate`。 |
| **AI-03** | `install.sh` & `bin/avt-server` | `install.sh --copy` 会把带有绝对路径 shebang 的 `server/.venv` 一起拷贝到 `~/.gemini/config/plugins/avt`，源目录移动后立刻断链；未校验未知参数与 Node 版本。 | `--copy` 模式排除 `server/.venv` 并在目标目录执行 `uv sync` 重建干净虚拟环境；新增未知参数报错、Node >= 20 检查与 `npm run typecheck` 前置门禁。 |

---

## 二、本次审计同步补全的高价值新能力

1. **`avt_doctor` 全链路一键体检**（MCP 工具 + 工作台体检弹窗）：检查 Python/Pillow、FFmpeg/ffprobe 及滤镜、中文字体、磁盘空间、`media_daemon`、`aitoken` 双站路由/延迟/余额、`/colab-gpu` 状态及残留 `.tmp` 一键清理。
2. **`$0` Animatic 零成本粗剪预演（`avt_preview_animatic` / `dry_run=True`）**：调用付费视频模型前，用纯代码动态分镜卡（`animatic_card`）+ 已上传锚点图（Ken Burns 推拉动效）+ 真实动效卡 + 字幕 + BGM 秒级合成 `$0.00` 预演片。
3. **开拍前分镜自动校验器（`avt_validate_storyboard` + 集成进 `avt_create_project`）**：提前拦截重复 ID、异常时长、参考音频缺少视觉锚点（`requires_visual_input`）、首帧缺锚点、画幅失配与超预算风险。
4. **多平台一键交付预设 + 外挂 `.vtt` + 高清封面 `cover.jpg`**：新增 `douyin_9x16`、`bilibili_16x9`、`cinema_21x9`、`square_1x1` 预设（含定制码率、安全区、EBU 响度标准）、同步导出 `.srt` + `.vtt` 并自动抽取高清封面 `cover.jpg`。
5. **全工程成本账本（Cost Ledger · `avt_cost_ledger`）**：按时间轴记录每笔真实/样片/直升/生图/零成本模拟调用明细，在 UI 弹窗与 MCP 工具均可一键对账。
6. **商业工作台深度微体验升级**：拖拽/上下移重排镜头、Take 星标锁定与历史并排对比、一键「提取尾帧续接下一镜」、多平台安全区下拉切换、键盘快捷键（`Space`/`←`/`→`/`G`）、实时费用超限预警条、素材搜索/筛选/上传进度条及「居中裁切 vs 毛玻璃填充」并排对比器。

---

## 三、自动化验证与真机 Chrome 自检结论

- **Python 服务端单测（`cd server && uv run pytest -v -W error`）**：`27 passed, 0 warnings, 0 failed`（100% Mock 网关 + 真实 Pillow/FFmpeg/ffprobe 验证，严格 `-W error` 零告警，零真实 API 扣费）。
- **商业工作台构建与类型检查（`cd ui && npm run typecheck && npm run build && npm test`）**：0 TypeScript 错误，单文件 `ui/dist/app.html` 体积 `784.9 KB`（远低于 10 MiB 限制）。
- **本机真实 Chrome Headless + CDP 渲染核验**：暗色主工作台、亮色主工作台、Doctor 体检弹窗、Cost Ledger 账本弹窗、520px 窄屏未登录引导态全部实测 **0 console errors、0 page errors、0 水平溢出**，并经人工读图完成对齐与防折行二次精修。
