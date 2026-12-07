# Antigravity Video Studio (`avt`) — Formal Invariants Specification

本规格文档与 [`server/invariants.py`](../server/invariants.py) 及 [`server/tests/test_invariants_formal.py`](../server/tests/test_invariants_formal.py) 三方同源，定义了 `AVT` 全链路 35 条可执行形式化不变量（`INV-001` ~ `INV-035`）。

---

## 一、安全与密钥防泄漏不变量（Security）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-001** | Zero Raw Secret Leakage | $\forall s \in \text{Secrets}: s \notin \text{redact\_text}(x) \land s \notin \text{JSON}(\text{redact\_obj}(o))$ | 明文 API Key / Bearer Token / URL 查询密钥泄漏至日志或 LLM 上下文 | `redaction.redact_text`, `redaction.redact_obj` |
| **INV-002** | Redaction Idempotence | $\forall x: \text{redact\_text}(\text{redact\_text}(x)) = \text{redact\_text}(x)$ | 二次脱敏破坏字段结构或产生不稳定输出 | `redaction.redact_text` |
| **INV-003** | Path ACL Containment & Anti-Traversal | $(\texttt{\textbackslash x00} \in r \lor \texttt{..} \in \text{parts}(r) \lor \text{realpath}(p) \notin R \cup F) \implies \neg\text{allowed}(p, r)$ | 任意宿主机目录读写 / 符号链接逃逸 / 路径穿越漏洞 | `media_daemon.MediaDaemon._is_path_allowed` |
| **INV-004** | Filename Sanitization Safety | $s = \text{sanitize}(x) \implies 1 \le |s| \le 180 \land s \notin \{.,..\} \land \{/,\backslash,\texttt{\textbackslash x00}\} \cap s = \emptyset$ | 上传或另存覆盖目录外敏感文件 | `media_daemon._sanitize_filename` |
| **INV-005** | Strict CORS Origin Whitelist | $\text{origin} \in \text{ExternalWeb} \implies \neg\text{allowed\_media}(o) \land \neg\text{allowed\_oauth}(o)$ | 恶意网页通过 `127.0.0.1` 跨域窃取本地视频/凭证 | `media_daemon._is_allowed_media_origin`, `auth_store._is_allowed_callback_origin` |
| **INV-006** | Private Credential File Mode 0600 | $\text{stat}(\texttt{credentials.json}).\text{mode} \mathbin{\&} \texttt{0o777} = \texttt{0o600}$ | 同机其他用户读取本地明文凭证 | `auth_store.AuthStore.save_api_key` |

## 二、认证与双站路由不变量（Auth）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-007** | Dual-Station Deterministic Routing | $k.\text{startswith}(\texttt{sk-cn-}) \iff \text{detect\_station}(k) = \texttt{cn}$ | 国内站 CNY 与国际站 USD 路由错乱导致 401 或币种错误 | `auth_store.detect_station_from_key` |
| **INV-008** | Loopback OAuth Anti-Replay | $\text{consumed} \implies \text{HTTP } 409;\ \text{state} \neq \text{sess.state} \implies \text{HTTP } 403$ | OAuth 回调重放攻击或 CSRF 劫持覆盖凭证 | `auth_store.BrowserAuthManager` |
| **INV-009** | API Key Format Validation | $|k.\text{strip}()| < 8 \lor \exists c \in k.\text{strip}(): \text{isspace}(c) \implies \text{ValueError}$ | 写入非法畸形密钥导致 HTTP Header 注入或 400 崩溃 | `auth_store.AuthStore.save_api_key` |

## 三、预算护栏与成本守恒不变量（Budget & Ledger）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-010** | Cost Monotonicity & Zero Motion Cost | $\text{motion\_card} \implies 0;\ 0 \le c_{480p} \le c_{720p} \le c_{1080p};\ d_1 \le d_2 \implies c(d_1) \le c(d_2)$ | 预算估算失真，误导用户花费决策 | `budget_guard.BudgetGuardManager.estimate_shot_cost` |
| **INV-011** | Account Balance Floor Hard Stop | $f > 0 \land (B \le f \lor B - c < f) \implies \text{blocked}(\texttt{min\_balance\_floor\_reached})$ | 批量任务击穿用户账户保底余额水位 | `budget_guard.BudgetGuardManager.check_can_submit` |
| **INV-012** | Project Budget Cap Hard Stop | $\text{spent} + \text{reserved} + c > \text{cap} + 10^{-6} \implies \text{blocked}(\texttt{project\_budget\_exceeded})$ | 并发或单镜任务突破单工程预算上限 | `budget_guard.BudgetGuardManager.check_can_submit` |
| **INV-013** | Multi-Chapter Pilot Safety Gate | $\text{req} \land (|C| > 1 \lor N_{\text{ai}} \ge \theta) \land \neg(\text{pilot} \lor \text{approved}) \implies \text{blocked}$ | 长课程未经第 1 章试拍确认直接整片扣费 | `budget_guard.BudgetGuardManager.check_can_submit` |
| **INV-014** | Cost Ledger Conservation | $|\text{total} - (\text{draft} + \text{final\_hd} + \text{image})| \le 10^{-3} \land (\text{simulated} \implies \Delta = 0)$ | 账本对账不平或 $0 预演计入真实支出 | `budget_guard.summarize_cost_ledger` |
| **INV-015** | Project Spend Non-Negativity & Zero Leak | $\text{charged} \ge 0 \land \text{reserved} \ge 0 \land (\text{status} \notin \{\text{submitting},\text{running}\} \implies \text{reserved} = 0)$ | 中断/取消后冻结额度永久泄漏，阻断后续正常任务 | `project_engine.ProjectManager._recalculate_spend` |

## 四、分镜与工程状态机不变量（Project）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-016** | Shot Reorder Permutation Bijection | $\text{multiset}(S_{\text{after}}) = \text{multiset}(S_{\text{before}}) \land [\text{index}] = [1..N]$ | 拖拽重排丢失或重复克隆镜头导致重复扣费 | `project_engine.ProjectManager.reorder_shots` |
| **INV-017** | Active Take Index Bounds | $(T = \emptyset \implies i = -1) \land (T \neq \emptyset \implies 0 \le i < |T|)$ | 选中越界 Take 导致合成/升级崩溃 | `project_engine.normalize_shot_dict` |
| **INV-018** | Seedance Reference Audio Visual Prerequisite | $\text{ref\_audio} \land \neg\text{visual\_ref} \implies \text{blocked}(\texttt{REQUIRES\_VISUAL\_INPUT})$ | 提交上游直接 422 报错浪费交互轮次 | `aitoken_client.prepare_video_request_payload` |
| **INV-019** | Idempotency Key Determinism & Format | $k = \text{idem}(p,s,a,x) \implies k \in \texttt{avt-}[0-9a-f]^{28} \land \text{deterministic}$ | 网络重试重复扣费或不同尝试碰撞被吞 | `aitoken_client.make_idempotency_key` |
| **INV-020** | Project Slug Root Containment | $\text{slug} \neq \emptyset \land \neg\text{slug.startswith}(\texttt{.}) \land (\text{root}/\text{slug}) \subseteq \text{root}$ | 恶意工程标题写穿 `projects_root` 目录 | `project_engine.slugify` |

## 五、媒体、排版与字幕管线不变量（Media）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-021** | Image Aspect Adaptation Seedance Bounds | $300 \le \min(w,h) \land \max(w,h) \le 6000 \land 2 \mid w \land 2 \mid h$ | 上游拒收超界/奇数分辨率锚点图或 H.264 编码失败 | `aitoken_client.crop_image_for_aspect` |
| **INV-022** | Subtitle Pagination Timing & Content Preservation | $\forall p: p.\text{start} < p.\text{end};\ \text{start}_i \le \text{start}_{i+1};\ \text{chars preserved}$ | 字幕吞字、时间倒流或 FFmpeg ASS/VTT 解析异常 | `composer.paginate_subtitle_segments` |
| **INV-023** | Subtitle Timestamp Format & Zero Clamp | $t < 0 \implies \text{clamped } 0;\ \text{SRT/VTT/ASS}$ 格式正则全匹配 | 非法负时间戳导致播放器字幕彻底失效 | `composer._format_srt_time`, `_format_vtt_time`, `_format_ass_time` |
| **INV-024** | Motion Easing, Color & Wrap Invariants | $\text{clamp} \in [0,1];\ \text{cubic}(0)=0,(1)=1;\ \text{RGB} \in [0,255];\ \text{wrap}$ 不丢字 | 动效溢出越界或板书丢字裁切 | `motion_renderer.wrap_text`, `lerp_color` |
| **INV-025** | Even Positive Resolution Dimensions | $w,h = \text{resolve\_dimensions}(ar, res) \implies w > 0 \land h > 0 \land 2 \mid w \land 2 \mid h$ | `libx264` `yuv420p` 遇到奇数尺寸直接退出报错 | `motion_renderer.resolve_dimensions` |

## 六、错误契约与工具一致性不变量（Errors & Parity）

| 编号 | 名称 | 数学 / 逻辑定义 | 违反后果 | 校验入口 |
| :--- | :--- | :--- | :--- | :--- |
| **INV-026** | Self-Healing Structured Error Contract | $d = \text{classify}(e).\text{to\_response\_dict}() \implies d[\text{ok}] = \text{False} \land \{\text{error\_code},\text{message},\text{error},\text{retryable},\text{fix\_hint},\text{next\_action}\} \subseteq \text{keys}(d)$ | AI Agent 无法判断可否重试与下一步修复动作 | `errors.classify_exception` |
| **INV-027** | Zero Secret Leakage in Domain Errors | $\text{secret} \notin \text{str}(\text{AVTError}/\text{AiTokenError}) \land \text{secret} \notin \text{dict}$ | 上游错误响应把 API Key 原样回传给模型或 UI | `errors.AVTError`, `aitoken_client.AiTokenError` |
| **INV-028** | SKILL.md <-> MCP Model-Visible Tool Parity | $\text{Tools}(\texttt{SKILL.md}) \subseteq \text{ModelVisibleTools}(\text{AVTStudioApp}) \land |\text{lines}(\texttt{SKILL.md})| \le 150$ | Skill 引导 AI 调用不存在或 UI 私有工具导致调用失败 | `avt_server.AVTStudioApp.build_tool_list` |
| **INV-029** | Non-Finite Float Budget Guard Fail-Closed | $\exists x \in \{\text{bal},\text{spent},\text{res},\text{cap},\text{next}\}: \neg\text{isfinite}(x) \implies \text{blocked}(\texttt{invalid\_numeric\_budget\_parameter})$ | `NaN`/`Inf` 浮点比较恒为 `False` 绕过余额保底与工程预算护栏 | `budget_guard.BudgetGuardManager.check_can_submit` |
| **INV-030** | Live Symlink-Swap TOCTOU Resistance & Output Containment | $\text{symlink\_swap}(\text{inside} \to \text{outside}) \implies \text{\_resolve\_allowed\_live} = \text{None};\ \text{outside output\_path} \implies \texttt{PATH\_NOT\_ALLOWED}$ | 0.5s 缓存窗口内符号链接替换读取宿主机文件或写穿工程根目录 | `media_daemon.MediaDaemon._resolve_allowed_live`, `avt_server.AVTStudioApp` |
| **INV-031** | Text vs Dict Secret Redaction Parity | $\forall k \in \{\text{password},\text{bearer\_token},\text{auth\_token},\text{id\_token},\text{private\_key},\text{apikey}\}: s \notin \text{redact\_text}(k\texttt{=}s)$ | 日志/异常堆栈泄露密码或非 `sk-` 令牌 | `redaction.redact_text` |
| **INV-032** | Colab Voice Filename Sanitization & Version Parity | $\text{output\_filename} \cap \{/, \texttt{..}\} = \emptyset \land \text{version}(\text{plugin/ui/server/pyproject})$ 全仓一致 | 恶意 `shot_id` 在 Colab 批处理脚本中路径穿越或前后端版本漂移 | `colab_voice_bridge.build_colab_voice_bundle` |
| **INV-033** | Regular-File Precondition on Anchor & BGM Inputs | $\text{dir} \lor \texttt{/dev/zero} \lor \texttt{\textbackslash x00} \implies \text{\_require\_regular\_file raises ValueError}$ | 传入目录或设备文件导致复制卡死或 FFmpeg 晦涩报错 | `avt_server._require_regular_file` |
| **INV-034** | Shot 5D Update Domain Validation | $d \notin [0.5,60] \lor \neg\text{isfinite}(d) \implies \text{ValueError};\ \text{str}(\text{anchor\_ids}) \mapsto [s]$ | 写入负时长/NaN 破坏成本与字幕，或单字符串锚点被逐字拆分 | `project_engine.ProjectManager.update_shot_5d` |
| **INV-035** | Download URL Scheme & Max-Bytes Containment | $\text{scheme} \notin \{\text{http},\text{https}\} \implies \text{ValueError};\ \text{bytes} > \text{max\_bytes} \implies \text{AiTokenError}$ | `file://` 等非法协议请求或异常大流写爆本地磁盘 | `aitoken_client.AiTokenClient.download_file` |
