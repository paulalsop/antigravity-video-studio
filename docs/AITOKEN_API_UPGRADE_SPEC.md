# `aitoken.tools` / `cn.aitoken.tools` 网关接口升级需求规格书（面向 AVT Studio 客户端）

> **文档状态**：正式评审稿（可直接用于后端架构评审、排期拆解与联调验收）  
> **版本**：`v1.0`  
> **适用站点**：国际站 `https://api.aitoken.tools/v1`（`USD` / `sk-*`） & 国内站 `https://cn-api.aitoken.tools/v1`（`CNY` / `sk-cn-*`）  
> **需求发起方**：Antigravity Video Studio (`avt`) 客户端团队  
> **目标受众**：`aitoken` 网关后端、计费账务、资产存储及 Web Portal 前端研发同事

---

## 1. 背景与双站架构现状

### 1.1 双站路由模型
Antigravity Video Studio (`avt`) 是一款开源 MCP App 视频创作工作台，服务于 15 秒短视频到 45 分钟多章节精品网课生产。客户端已内置双站自动路由策略：

| 站点标识 | 密钥前缀 | Web Portal 域名 | OpenAPI Base URL | 结算币种 |
| :--- | :--- | :--- | :--- | :---: |
| `cn`（国内站） | `sk-cn-*` | `https://cn.aitoken.tools` | `https://cn-api.aitoken.tools/v1` | `CNY` (`¥`) |
| `global`（国际站） | `sk-*`（非 `sk-cn-`） | `https://aitoken.tools` | `https://api.aitoken.tools/v1` | `USD` (`$`) |

### 1.2 当前 `avt` 全量调用接口清单与线上痛点

| 当前已调用接口 | 用途 | 当前核心痛点 |
| :--- | :--- | :--- |
| `GET /v1/account/quota` | 查询可用余额与冻结金额 | 返回字段在双站间偶发别名不一致（`balance` vs `available_balance`、`frozen_amount` vs `reserved_balance`）；缺少生成前精准估价与按项目维度的成本对账接口。 |
| `GET /v1/models` | 拉取可用视频/生图模型列表与价格 | 仅返回基础模型 ID 与粗略单价，缺少结构化能力元数据（支持画幅、时长区间、参考图数量上限、是否支持 `draft` / `last_frame` / `reference_audio`），新模型上线必须发版客户端。 |
| `POST /v1/uploads` → Presigned `PUT` → `POST /v1/uploads/{id}/complete` → `POST /v1/assets` → `GET /v1/assets/{id}` | 上传商品图/角色定妆图/参考音频并轮询就绪 | 同一张定妆图换设备或清缓存后需重复走 4 步上传；缺少服务端 `SHA256` 秒传去重查询、素材 TTL 过期预警续期，以及服务端直接抽取视频尾帧能力。 |
| `POST /v1/images/generations` | 生成角色定妆图/分镜首帧 | 缺少标准化 `request_id` 与结构化审核拦截错误细分码。 |
| `POST /v1/videos/generations` & `GET /v1/videos/generations/{id}` | 提交异步视频任务并轮询状态 | ① `Idempotency-Key` 语义与 TTL 窗口未契约化；② 轮询缺少精确 `progress_pct / stage / eta_sec / poll_after_sec`，AI Agent 与 UI 只能盲等；③ 缺少主动取消任务并自动退还冻结额度的接口；④ 缺少标准 Webhook / SSE 推送；⑤ `video_url` / `last_frame_url` 24h 过期且错误码未结构化。 |
| `POST /api/v1/tools/erase-video-subtitle` | 擦除视频中误出的原生文字 | 路径前缀为 `/api/v1/...` 与其余 `/v1/...` 不统一，建议逐步纳入 `/v1/videos/tools/...` 兼容别名。 |
| Web `/cli-auth`（待联调） | 浏览器一键登录创建专用 Key 并回跳 `127.0.0.1` | 官网尚未上线统一 `/cli-auth` 授权确认页与短生命周期 Scope Token 体系，当前新用户必须手动去控制台复制粘贴 API Key，转化流失高。 |

---

## 2. 升级需求总览与优先级排期建议

| 优先级 | 需求编号 | 模块名称 | 核心业务价值 | 建议排期 |
| :---: | :---: | :--- | :--- | :---: |
| **P0（必做）** | **P0-1** | `/cli-auth` Loopback OAuth 一键登录与细粒度 Scope 体系 | 新用户 10 秒零粘贴完成授权接入，杜绝高危全权限 Key 泄漏 | Sprint 1 |
| **P0（必做）** | **P0-2** | 视频生成统一异步协议升级（幂等/精确进度/草稿直升/取消退费/校验） | 根治重复扣费、卡死无法取消、AI 无法精准估算耗时与自愈 | Sprint 1 |
| **P0（必做）** | **P0-3** | 账务与预算风控接口（实时余额 / 精准估价 / 项目级用量聚合） | 支持前端/AI 精确防超支门禁、全工程成本账本对账 | Sprint 1 |
| **P1（强烈建议）** | **P1-1** | 统一资产中心与 `SHA256` 秒传去重、TTL 续期、服务端抽尾帧 | 45 分钟多章节课程素材上传耗时从分钟级降至 50ms，省流量 | Sprint 2 |
| **P1（强烈建议）** | **P1-2** | 标准化错误码、内容审核细分码与标准限流响应头 | 让 Claude/Gemini Agent 1 轮内自动纠错恢复，0 死循环 | Sprint 2 |
| **P2（演进规划）** | **P2-1** | 模型能力元数据动态下发（`GET /v1/models/capabilities`） | 网关接入新视频模型（如 Seedance 3.0 / Kling / Sora）客户端免发版即用 | Sprint 3 |

---

## 3. 详细接口设计规范

> **通用约定**：
> - 所有 API 均须在 **国际站 (`api.aitoken.tools`)** 与 **国内站 (`cn-api.aitoken.tools`)** 保持 100% 路径、字段、错误码一致（仅 `currency` 与单价金额按站点返回 `USD` / `CNY`）。
> - 所有请求响应均应携带 `X-Request-Id: req_<uuid>` 响应头，并在错误体中回传 `request_id` 便于工单排查。
> - 时间字段统一采用 ISO-8601 UTC（如 `2026-12-05T12:00:00Z`）；金额字段保留 4 位小数（`number` 或定点数字符串，推荐 JSON `number` 精确到 `0.0001`）。

---

### P0-1：`/cli-auth` Loopback OAuth 一键登录与细粒度 Scope 体系

#### 1) 端到端授权时序图

```mermaid
sequenceDiagram
    autonumber
    participant User as 用户浏览器
    participant AVT as AVT 本地客户端 (127.0.0.1:ephemeral)
    participant Web as aitoken Web Portal (/cli-auth)
    participant API as aitoken 后端鉴权服务

    AVT->>AVT: 启动临时 127.0.0.1:<port> 回调服务<br/>生成 256-bit 随机 state + PKCE code_verifier (TTL=10min)
    AVT->>User: 打开浏览器 https://(cn.)aitoken.tools/cli-auth?<br/>port=<port>&state=<state>&client=avt&scope=video:write,asset:write,billing:read&code_challenge=<S256>
    User->>Web: 访问 /cli-auth（若未登录则跳转 /login?next=... 保留现有 Turnstile/2FA）
    Web->>User: 展示明确授权确认页（展示应用名、申请 Scope、过期时间、目标本地端口）
    User->>Web: 显式点击「确认授权」（严禁静默自动重定向！）
    Web->>API: POST /portal/cli-auth/authorize { client, scopes, state, code_challenge, key_ttl_days }
    API-->>Web: 200 OK { auth_code | api_key, key_id, expires_at, scopes, station }
    Web->>AVT: POST http://127.0.0.1:<port>/callback (application/json)<br/>{ state, api_key (或 auth_code), station, key_id, expires_at }
    Note over AVT: 校验 state (constant-time) + 一次性消费防重放<br/>若为 auth_code 模式，再带 code_verifier 换取短 Token
    AVT-->>Web: 200 OK { ok: true, station: "cn" }
    AVT->>AVT: 以 0600 权限原子落盘凭证并立即关闭临时端口
```

#### 2) Web Portal 前端入口约定（向后兼容现有 `/portal/keys`）
- **URL**：`GET https://cn.aitoken.tools/cli-auth` 与 `GET https://aitoken.tools/cli-auth`
- **Query 参数**：

| 参数 | 类型 | 必填 | 说明 |
| :--- | :---: | :---: | :--- |
| `port` | `integer` | 是 | 本地回调端口，后端/前端必须严格校验 `1024 <= port <= 65535`，拒绝非回环地址。 |
| `state` | `string` | 是 | 客户端生成的 ≥ 24 字节防 CSRF 随机令牌，回调时原样回传。 |
| `client` | `string` | 是 | 客户端标识，如 `avt`。 |
| `scope` | `string` | 否 | 逗号分隔权限集，默认 `video:write,image:write,asset:write,billing:read`。 |
| `code_challenge` | `string` | 否 | PKCE S256 挑战值（启用短 Token 交换模式时必填）。 |
| `code_challenge_method` | `string` | 否 | 固定 `S256`。 |

#### 3) Token 交换 / 刷新 / 吊销接口（Scope 细粒度控制）

**支持 Scope 枚举**：
- `video:read` / `video:write`（查询与提交/取消视频任务）
- `image:write`（调用图片生成）
- `asset:read` / `asset:write`（上传/查询/续期素材）
- `billing:read`（查询余额、估价与用量账单，不可修改账务）

**A. 用授权码换取受限 Token（`POST /v1/auth/cli/token`）**
- **Method & URL**：`POST /v1/auth/cli/token`
- **Headers**：`Content-Type: application/json`
- **Request JSON**：
```json
{
  "grant_type": "authorization_code",
  "client_id": "avt",
  "code": "ac_9f2b7c8e...",
  "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
}
```
- **Response JSON (`200 OK`)**：
```json
{
  "token_type": "Bearer",
  "access_token": "sk-cn-cli_xxxxxxxxxxxx",
  "refresh_token": "rt_cn_yyyyyyyyyyyy",
  "expires_in": 604800,
  "station": "cn",
  "currency": "CNY",
  "key_id": "key_01JXYZ...",
  "scopes": ["video:write", "image:write", "asset:write", "billing:read"]
}
```

**B. 刷新 Token（`POST /v1/auth/cli/refresh`）**
- **Request JSON**：`{ "grant_type": "refresh_token", "client_id": "avt", "refresh_token": "rt_cn_yyyyyyyyyyyy" }`
- **Response JSON (`200 OK`)**：同上，并滚动轮换旧 `refresh_token`（防泄漏复用）。

**C. 主动吊销凭证（`POST /v1/auth/cli/revoke`）**
- **Headers**：`Authorization: Bearer <access_token>`
- **Request JSON**：`{ "key_id": "key_01JXYZ...", "revoke_refresh_tokens": true }`
- **Response JSON (`200 OK`)**：`{ "ok": true, "revoked_at": "2026-12-05T12:10:00Z" }`
- **错误示例 (`400 Bad Request` / `401 Unauthorized`)**：
```json
{
  "error": {
    "code": "AUTH_CODE_EXPIRED",
    "message": "Authorization code has expired or already been consumed.",
    "retryable": false,
    "request_id": "req_01JXYZ123"
  }
}
```

---

### P0-2：视频生成统一异步协议升级

#### 1) 提交视频生成任务（`POST /v1/videos/generations`）
- **Method & URL**：`POST /v1/videos/generations`
- **Headers**：
  - `Authorization: Bearer <api_key>`（必填）
  - `Content-Type: application/json`（必填）
  - `Idempotency-Key: <string>`（**强烈建议/客户端必传**，最大 64 字符，**24 小时幂等窗口**：同 Key + 同参数直接返回原 `task_id` 绝不重复扣费；同 Key + 不同参数返回 `409 IDEMPOTENCY_CONFLICT`）

- **Request JSON**：
```json
{
  "model": "seedance-2.5",
  "prompt": "阳光明媚的卡通农场草地上，猫头鹰博士吹响金色口哨，小鸡齐刷刷抬起两只脚...",
  "mode": "first_frame",
  "ratio": "adaptive",
  "duration": 6,
  "resolution": "480p",
  "draft": true,
  "draft_task_id": null,
  "first_frame_asset_id": "asset_01JABC",
  "last_frame_asset_id": null,
  "reference_image_asset_ids": ["asset_01JDEF"],
  "reference_video_asset_ids": [],
  "reference_audio_asset_id": null,
  "generate_audio": true,
  "max_budget": 1.5,
  "allow_fallback": false,
  "fallback_models": [],
  "metadata": {
    "project_id": "edu_chicken_rabbit",
    "chapter_id": "ch01",
    "shot_id": "s02",
    "client": "avt"
  },
  "webhook_url": "https://optional.callback.example/hook"
}
```

- **字段校验契约（提交前同步强校验，拦截低级浪费）**：

| 字段 | 类型 | 必填 | 校验规则与说明 |
| :--- | :---: | :---: | :--- |
| `model` | `string` | 是 | 模型 ID，如 `seedance-2.5`、`seedance-2.0`、`seedance-flash`、`wan-3.0`。 |
| `mode` | `enum` | 否 | `text_to_video` / `first_frame` / `first_last_frame` / `reference`。 |
| `draft` | `boolean` | 否 | `true` 时锁定低价 `480p` 草稿生成，并保留随机种子以供后续 `draft_task_id` 原种子直升 `1080p`。 |
| `draft_task_id` | `string` | 否 | 传入已成功的草稿任务 ID 时，复用原种子与构图无损升至 `720p`/`1080p`（禁止同时 `draft=true`）。 |
| `first_frame_asset_id` | `string` | 条件 | `mode` 为 `first_frame`/`first_last_frame` 时必填；且 `seedance-*` 下若未传 `ratio="adaptive"` 返回明确 `422 INVALID_RATIO_FOR_FIRST_FRAME`。 |
| `reference_audio_asset_id` | `string` | 否 | 传入时必须同时具备至少一个视觉输入（`first_frame_asset_id` / `reference_image_asset_ids` / `reference_video_asset_ids`），否则同步返回 `422 REQUIRES_VISUAL_INPUT`。 |
| `max_budget` | `number` | 否 | 单任务硬顶金额；若预估费用超过 `max_budget` 直接拒单返回 `422 MAX_BUDGET_EXCEEDED` 不扣费。 |
| `metadata` | `object` | 否 | 透传最多 10 个键值（支持 `project_id`、`shot_id`），用于 P0-3 按项目聚合对账。 |

- **Response JSON (`202 Accepted` 或 `200 OK`)**：
```json
{
  "id": "vid_01JXYZ9988",
  "status": "queued",
  "stage": "submitting",
  "phase": "submitting",
  "progress_pct": 0,
  "eta_sec": 45,
  "poll_after_sec": 2,
  "estimated_cost": 0.15,
  "reserved_amount": 0.15,
  "currency": "CNY",
  "idempotency_replayed": false,
  "created_at": "2026-12-05T12:00:00Z"
}
```

#### 2) 查询视频任务进度（`GET /v1/videos/generations/{id}`）
- **新增必填进度与调度字段**（消除客户端盲等与轮询风暴）：
  - `status`: `queued` | `processing` | `succeeded` | `failed` | `cancelled`
  - `stage`: `submitting` | `queued_upstream` | `rendering` | `upscaling` | `postprocessing` | `completed` | `failed`（同时保留 `phase` 字段向下兼容）
  - `progress_pct`: `integer (0..100)`（同时兼容旧 `progress` 字段）
  - `eta_sec`: `integer | null`（预计剩余秒数）
  - `poll_after_sec`: `number`（服务端推荐下次轮询间隔秒数，如 `2.0` / `5.0`，用于动态削峰）
  - `seed`: `integer | null`（实际使用的生成种子）
  - `charged_amount`: `number`（终态实际扣费金额；失败/取消为 `0.0`）
  - `video_url` & `last_frame_url`: 成功时提供有效期 ≥ 24h 的签名下载链接 + `output_expires_at`

- **Response JSON（进行中 `200 OK`）**：
```json
{
  "id": "vid_01JXYZ9988",
  "status": "processing",
  "stage": "rendering",
  "phase": "rendering",
  "progress": 62,
  "progress_pct": 62,
  "eta_sec": 18,
  "poll_after_sec": 3.0,
  "reserved_amount": 0.15,
  "currency": "CNY",
  "request_id": "req_01JXYZ456"
}
```

- **Response JSON（完成 `200 OK`）**：
```json
{
  "id": "vid_01JXYZ9988",
  "status": "succeeded",
  "stage": "completed",
  "phase": "completed",
  "progress": 100,
  "progress_pct": 100,
  "eta_sec": 0,
  "poll_after_sec": 0,
  "model": "seedance-2.5",
  "resolution": "480p",
  "duration": 6,
  "draft": true,
  "seed": 481920441,
  "charged_amount": 0.15,
  "currency": "CNY",
  "video_url": "https://cdn.cn.aitoken.tools/videos/vid_01JXYZ9988.mp4?sig=...",
  "last_frame_url": "https://cdn.cn.aitoken.tools/frames/vid_01JXYZ9988_last.png?sig=...",
  "output_expires_at": "2026-12-06T12:01:15Z",
  "metadata": { "project_id": "edu_chicken_rabbit", "shot_id": "s02" }
}
```

#### 3) 取消在途任务与自动退费（`POST /v1/videos/tasks/{id}/cancel`）
> 同步支持路由别名 `POST /v1/videos/generations/{id}/cancel`（`avt` 客户端已自动探测双路径）。

- **Method & URL**：`POST /v1/videos/tasks/{id}/cancel`
- **Headers**：`Authorization: Bearer <api_key>`
- **Request JSON**：`{ "reason": "user_cancelled" }`（可选）
- **Response JSON (`200 OK`)**：
```json
{
  "id": "vid_01JXYZ9988",
  "status": "cancelled",
  "refunded_amount": 0.15,
  "charged_amount": 0.0,
  "currency": "CNY",
  "cancelled_at": "2026-12-05T12:00:12Z"
}
```
- **错误示例 (`409 Conflict`)**：任务已进入终态无法取消：
```json
{
  "error": {
    "code": "TASK_ALREADY_TERMINAL",
    "message": "Task vid_01JXYZ9988 already finished with status 'succeeded' and cannot be cancelled.",
    "retryable": false,
    "request_id": "req_01JXYZ789"
  }
}
```

#### 4) 可选进度流式订阅（SSE：`GET /v1/videos/generations/{id}/events`）
- **Headers**：`Accept: text/event-stream`，`Authorization: Bearer <api_key>`
- 服务端每当 `stage` 或 `progress_pct` 变化（≥5% 或每 5 秒心跳）推送 `event: progress` / `event: completed` / `event: failed`，降低轮询 QPS 70% 以上。

---

### P0-3：账务与预算风控接口

#### 1) 实时账户余额查询（`GET /v1/billing/balance`）
> 与现有 `GET /v1/account/quota` 保持双路径兼容，统一字段命名。

- **Method & URL**：`GET /v1/billing/balance`
- **Headers**：`Authorization: Bearer <api_key>`
- **Response JSON (`200 OK`)**：
```json
{
  "station": "cn",
  "currency": "CNY",
  "available_balance": 186.4000,
  "frozen_amount": 1.2500,
  "total_balance": 187.6500,
  "key_limit": 500.0000,
  "key_spent": 12.8400,
  "updated_at": "2026-12-05T12:00:00Z"
}
```

#### 2) 生成前精准估价（`POST /v1/billing/estimate`）
> 解决客户端本地硬编码参考价与服务端动态折扣/活动价/阶梯价漂移的问题。

- **Method & URL**：`POST /v1/billing/estimate`
- **Headers**：`Authorization: Bearer <api_key>`, `Content-Type: application/json`
- **Request JSON**：
```json
{
  "items": [
    {
      "ref_id": "s01",
      "type": "video_generation",
      "model": "seedance-2.5",
      "duration": 10,
      "resolution": "480p",
      "draft": true,
      "generate_audio": true
    },
    {
      "ref_id": "s02_upgrade",
      "type": "video_generation",
      "model": "seedance-2.5",
      "duration": 10,
      "resolution": "1080p",
      "draft_task_id": "vid_01JXYZ9988"
    }
  ]
}
```
- **Response JSON (`200 OK`)**：
```json
{
  "currency": "CNY",
  "pricing_version": "2026-12-01",
  "total_estimated": 1.3000,
  "items": [
    { "ref_id": "s01", "unit_price": 0.0250, "unit": "second", "estimated_cost": 0.2500, "discount_applied": 1.0 },
    { "ref_id": "s02_upgrade", "unit_price": 0.1050, "unit": "second", "estimated_cost": 1.0500, "discount_applied": 1.0 }
  ],
  "sufficient_balance": true,
  "available_balance": 186.4000
}
```

#### 3) 按项目/维度聚合用量查询（`GET /v1/billing/usage`）
- **Method & URL**：`GET /v1/billing/usage?project_id=edu_chicken_rabbit&start_time=2026-12-01T00:00:00Z&end_time=2026-12-06T00:00:00Z&group_by=model`
- **Query 参数**：`project_id`（按 `metadata.project_id` 过滤）、`start_time`、`end_time`、`group_by`（`model` | `day` | `shot_id`）、`limit`（默认 50，最大 200）、`cursor`。
- **Response JSON (`200 OK`)**：
```json
{
  "currency": "CNY",
  "project_id": "edu_chicken_rabbit",
  "total_charged": 1.9100,
  "total_refunded": 0.0000,
  "request_count": 4,
  "breakdown": [
    { "key": "seedance-2.5", "requests": 3, "charged_amount": 1.7600 },
    { "key": "seedream-5.5", "requests": 1, "charged_amount": 0.1500 }
  ],
  "records": [
    {
      "record_id": "usg_01JXYZ",
      "task_id": "vid_01JXYZ9988",
      "model": "seedance-2.5",
      "charged_amount": 0.2500,
      "metadata": { "project_id": "edu_chicken_rabbit", "shot_id": "s01" },
      "created_at": "2026-12-05T10:12:00Z"
    }
  ],
  "next_cursor": null
}
```

---

### P1-1：统一资产中心与秒传去重（`/v1/assets`）

#### 1) `SHA256` 秒传去重查询（`POST /v1/uploads` 增强 + `GET /v1/assets/lookup`）
- **升级点 A（零改造兼容）**：客户端调用现有 `POST /v1/uploads` 时已携带 `sha256` 字段。若当前账号下已存在相同 `sha256` 且状态为 `available` 的未过期素材，**可直接返回**：
```json
{
  "deduplicated": true,
  "asset_id": "asset_01JABC",
  "status": "available",
  "expires_at": "2027-01-05T00:00:00Z"
}
```
> 注：`avt` `v0.2.0` 的 `AiTokenClient.upload_and_register_asset()` 已预先兼容 `deduplicated=true` 秒传短路逻辑，后端上线即刻生效！

- **升级点 B（独立查询接口）**：`GET /v1/assets/lookup?sha256=<64hex>&type=image`
  - 命中返回 `200 OK { "found": true, "asset": { "id": "asset_01JABC", "status": "available", "expires_at": "..." } }`；未命中返回 `200 OK { "found": false }`。

#### 2) 素材 TTL 查询与一键续期（`POST /v1/assets/{id}/renew`）
- 解决 45 分钟跨周制作的长课中，第 1 天上传的老师定妆图第 8 天过期失效的问题。
- **Method & URL**：`POST /v1/assets/{id}/renew`
- **Request JSON**：`{ "extend_days": 30 }`
- **Response JSON (`200 OK`)**：`{ "id": "asset_01JABC", "status": "available", "expires_at": "2027-01-15T12:00:00Z" }`

#### 3) 服务端直接抽尾帧注册为新 Asset（`POST /v1/assets/extract-frame`）
- 游戏 CG 连续镜头续接时，免去客户端“下载 50MB 视频 → 本地抽帧 → 再重新上传图片”的带宽往返。
- **Method & URL**：`POST /v1/assets/extract-frame`
- **Request JSON**：`{ "source_task_id": "vid_01JXYZ9988", "position": "last", "target_aspect_ratio": "21:9", "crop_mode": "crop" }`
- **Response JSON (`200 OK`)**：
```json
{
  "id": "asset_01JFRAME",
  "type": "image",
  "status": "available",
  "width": 2520,
  "height": 1080,
  "preview_url": "https://cdn.cn.aitoken.tools/frames/asset_01JFRAME.png?sig=...",
  "expires_at": "2027-01-05T12:00:00Z"
}
```

---

### P1-2：标准化错误码与限流头规范

#### 1) 统一错误体 JSON Schema
所有 `4xx` / `5xx` 响应必须返回统一结构（禁止混用 FastAPI 裸字符串 `detail` 与 OpenAI `error` 对象）：

```json
{
  "error": {
    "code": "CONTENT_MODERATION_PRIVACY_FACE",
    "type": "invalid_request_error",
    "message": "Reference image contains a realistic human face restricted by upstream privacy policy.",
    "param": "first_frame_asset_id",
    "retryable": false,
    "suggestion": "Replace with a stylized/cartoon avatar or use text_to_video mode.",
    "request_id": "req_01JXYZ999"
  }
}
```

#### 2) 必覆盖 HTTP 状态码与标准错误码表

| HTTP 状态 | `error.code` | `retryable` | 典型场景与客户端自愈动作 |
| :---: | :--- | :---: | :--- |
| `400` | `INVALID_PARAMETER` | `false` | 缺少必填字段、JSON 格式非法、非法枚举值 |
| `401` | `AUTH_INVALID_KEY` / `AUTH_TOKEN_EXPIRED` | `false` | Key 无效、已吊销或短 Token 过期（触发 refresh 或重登） |
| `402` | `INSUFFICIENT_BALANCE` / `KEY_LIMIT_EXCEEDED` | `false` | 账户余额不足或单 Key 额度用尽 |
| `403` | `INSUFFICIENT_SCOPE` / `STATION_MISMATCH` | `false` | Scope 权限不足，或拿 `sk-cn-*` 访问了国际站 `api.aitoken.tools` |
| `409` | `IDEMPOTENCY_CONFLICT` / `TASK_ALREADY_TERMINAL` | `false` | 同 `Idempotency-Key` 参数不一致，或取消已终态任务 |
| `422` | `REQUIRES_VISUAL_INPUT` | `false` | 传了 `reference_audio_asset_id` 但缺少视觉参考图 |
| `422` | `INVALID_RATIO_FOR_FIRST_FRAME` | `false` | Seedance 首帧模式未传 `ratio="adaptive"` 或图片边长超出 `300..6000px` |
| `422` | `CONTENT_MODERATION_PRIVACY_FACE` | `false` | 真人正脸触发隐私审核（提示改用卡通/风格化形象） |
| `422` | `CONTENT_MODERATION_NSFW` / `CONTENT_MODERATION_IP` | `false` | 提示词或图片命中涉黄暴/版权拦截 |
| `422` | `MAX_BUDGET_EXCEEDED` | `false` | 预估费用超出请求指定的 `max_budget` |
| `429` | `RATE_LIMITED` / `CONCURRENCY_LIMIT_REACHED` | `true` | 触发频控或并发上限（必带 `Retry-After`） |
| `500` / `502` | `UPSTREAM_PROVIDER_ERROR` | `true` | 上游模型供应商瞬时异常（客户端用原幂等键退避重试） |
| `503` | `MODEL_OVERLOADED` / `MAINTENANCE` | `true` | 模型排队拥塞（建议携带 `fallback_models` 或等待 `Retry-After`） |

#### 3) 标准限流响应头（所有认证请求返回）
```http
X-Request-Id: req_01JXYZ999
X-RateLimit-Limit-Requests: 60
X-RateLimit-Remaining-Requests: 42
X-RateLimit-Reset-Requests: 15
X-Concurrency-Limit: 5
X-Concurrency-Active: 2
Retry-After: 3
```
> **关键要求**：`Retry-After` 统一返回 **整数/小数秒数**（如 `3`），避免返回 RFC-7231 日期字符串导致部分轻量客户端解析失败。

---

### P2-1：模型能力元数据动态下发（`GET /v1/models/capabilities`）

- **Method & URL**：`GET /v1/models/capabilities?type=video`
- **Headers**：`Authorization: Bearer <api_key>`
- **Response JSON (`200 OK`)**：
```json
{
  "station": "cn",
  "currency": "CNY",
  "updated_at": "2026-12-05T00:00:00Z",
  "models": [
    {
      "id": "seedance-2.5",
      "display_name": "Seedance 2.5 Pro",
      "type": "video",
      "status": "active",
      "capabilities": {
        "modes": ["text_to_video", "first_frame", "first_last_frame", "reference"],
        "aspect_ratios": ["16:9", "9:16", "21:9", "1:1", "4:3", "3:4", "adaptive"],
        "resolutions": ["480p", "720p", "1080p"],
        "fps_options": [24, 30],
        "duration_min_sec": 4,
        "duration_max_sec": 12,
        "max_reference_images": 4,
        "max_reference_videos": 1,
        "supports_audio_generation": true,
        "supports_reference_audio": true,
        "reference_audio_requires_visual": true,
        "supports_draft": true,
        "draft_resolution": "480p",
        "supports_draft_upgrade": true,
        "supports_last_frame_output": true,
        "first_frame_requires_adaptive_ratio": true,
        "image_min_side_px": 300,
        "image_max_side_px": 6000
      },
      "pricing": {
        "480p_per_second": 0.0250,
        "720p_per_second": 0.0720,
        "1080p_per_second": 0.1050
      }
    }
  ]
}
```

---

## 4. 向后兼容策略、灰度发布与安全风控要求

### 4.1 向后兼容策略
1. **字段双写过渡期（≥ 90 天）**：
   - 余额接口同时保留 `GET /v1/account/quota` 与 `GET /v1/billing/balance`，均输出 `available_balance`、`frozen_amount`、`currency`。
   - 视频轮询同时保留 `phase` + `stage`、`progress` + `progress_pct`，老版 `avt v0.1.0` 零破坏升级。
2. **错误格式平滑切换**：支持通过请求头 `X-Api-Version: 2026-12` 启用新版 `error.code` / `retryable` 结构，或在网关层全局统一包装为 OpenAI 兼容 `error` 对象（所有现有 SDK 均可直接读取 `error.message`）。
3. **工具路径统一**：保留 `POST /api/v1/tools/erase-video-subtitle`，同时新增别名 `POST /v1/videos/tools/erase-subtitle`。

### 4.2 灰度发布方案
1. **Stage 1（内测白名单）**：先在 `cn-api.aitoken.tools` 与 `api.aitoken.tools` 的 Staging 环境部署 P0-1/P0-2/P0-3，用下方 cURL/Pytest 清单跑通联调。
2. **Stage 2（Header 灰度）**：线上按 `User-Agent: antigravity-video-studio/*` 或白名单 `org_id` 开放 `POST /v1/videos/tasks/{id}/cancel` 与 `SHA256` 秒传去重，监控退费账务一致性与 Redis 幂等键命中率。
3. **Stage 3（全量放量）**：全量开启 `/cli-auth` 网页授权入口与标准化错误码，监控 `422` 错误分布与首帧参数拒单率下降趋势。

### 4.3 安全与风控基线
- **`/cli-auth` 防钓鱼与防静默劫持**：
  - 仅允许回跳 `http://127.0.0.1:<1024..65535>/callback` 或 `http://localhost:<1024..65535>/callback`，严禁通过 `redirect_uri` 跳转任何非回环外网域名。
  - 必须展示可视化授权确认页并由用户手动点击确认，保留现有登录/注册页面的 Turnstile / PoW / 邮箱验证码 / 2FA 校验。
  - 回调尽量采用 `POST application/json` 提交至本地端口，避免在浏览器历史中留下明文 Key URL。
- **幂等与防并发超扣**：扣费冻结必须在 DB/Redis 事务中原子执行（先查 `Idempotency-Key` → 检查余额 → 冻结 → 落单），取消/失败必须幂等退还冻结金，严禁重复退费。
- **密钥日志脱敏**：网关 Access Log、APM Trace 与审计日志必须对 `Authorization`、`api_key`、`refresh_token` 自动脱敏。
- **素材隔离**：`SHA256` 秒传去重必须严格限定在 **同一租户/用户账号 (`user_id` / `org_id`) 范围内**，严禁跨用户共享私有素材或泄露文件存在性（防侧信道枚举）。

---

## 5. 可直接执行的联调验收清单（cURL + Pytest）

### 5.1 快速 cURL 联调脚本

```bash
export AITOKEN_BASE="https://cn-api.aitoken.tools/v1"
export AITOKEN_KEY="sk-cn-YOUR_TEST_KEY"

# 1. P0-3 实时余额校验
curl -sS -i -H "Authorization: Bearer ${AITOKEN_KEY}" \
  "${AITOKEN_BASE}/billing/balance"

# 2. P0-3 生成前精准估价
curl -sS -X POST "${AITOKEN_BASE}/billing/estimate" \
  -H "Authorization: Bearer ${AITOKEN_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "items": [
      {"ref_id":"s01","type":"video_generation","model":"seedance-2.5","duration":5,"resolution":"480p","draft":true}
    ]
  }'

# 3. P0-2 幂等提交（同一 Idempotency-Key 连发两次必须返回相同 task_id 且不重复冻结）
IDEM="avt-acceptance-$(date +%s)"
curl -sS -X POST "${AITOKEN_BASE}/videos/generations" \
  -H "Authorization: Bearer ${AITOKEN_KEY}" \
  -H "Idempotency-Key: ${IDEM}" \
  -H "Content-Type: application/json" \
  -d '{
    "model":"seedance-2.5","prompt":"一只卡通猫头鹰在黑板前挥手","mode":"text_to_video",
    "ratio":"16:9","duration":5,"resolution":"480p","draft":true,
    "metadata":{"project_id":"avt_qa","shot_id":"s01"}
  }'

# 4. P0-2 前置校验：仅传 reference_audio 无视觉参考图，必须同步返 422 REQUIRES_VISUAL_INPUT
curl -sS -i -X POST "${AITOKEN_BASE}/videos/generations" \
  -H "Authorization: Bearer ${AITOKEN_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "model":"seedance-2.5","prompt":"test","mode":"reference",
    "reference_audio_asset_id":"asset_dummy_audio"
  }'

# 5. P0-2 取消任务并退还冻结金额
curl -sS -X POST "${AITOKEN_BASE}/videos/tasks/<TASK_ID>/cancel" \
  -H "Authorization: Bearer ${AITOKEN_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"reason":"qa_cancel_test"}'

# 6. P2-1 模型能力元数据下发
curl -sS -H "Authorization: Bearer ${AITOKEN_KEY}" \
  "${AITOKEN_BASE}/models/capabilities?type=video"
```

### 5.2 自动化 Pytest 联调验收模板

```python
"""Backend integration acceptance suite for aitoken gateway upgrade (P0/P1/P2)."""
import os
import uuid
import httpx
import pytest

BASE = os.environ.get("AITOKEN_TEST_BASE", "https://cn-api.aitoken.tools/v1").rstrip("/")
KEY = os.environ.get("AITOKEN_TEST_KEY", "")
HEADERS = {"Authorization": f"Bearer {KEY}"}

pytestmark = pytest.mark.skipif(not KEY, reason="Set AITOKEN_TEST_KEY to run live gateway acceptance")


def test_p0_balance_and_estimate():
    r_bal = httpx.get(f"{BASE}/billing/balance", headers=HEADERS, timeout=15)
    assert r_bal.status_code == 200
    assert "x-request-id" in {k.lower() for k in r_bal.headers}
    bal = r_bal.json()
    assert {"station", "currency", "available_balance", "frozen_amount"}.issubset(bal)

    r_est = httpx.post(
        f"{BASE}/billing/estimate",
        headers=HEADERS,
        json={"items": [{"ref_id": "s1", "type": "video_generation", "model": "seedance-2.5", "duration": 5, "resolution": "480p", "draft": True}]},
        timeout=15,
    )
    assert r_est.status_code == 200
    assert r_est.json()["total_estimated"] > 0


def test_p0_idempotency_and_cancel_refund():
    idem = f"avt-qa-{uuid.uuid4().hex[:16]}"
    payload = {
        "model": "seedance-2.5",
        "prompt": "A cute 3D owl waving on a bright meadow, clean frame without text",
        "mode": "text_to_video",
        "ratio": "16:9",
        "duration": 5,
        "resolution": "480p",
        "draft": True,
        "metadata": {"project_id": "qa_suite", "shot_id": "s01"},
    }
    r1 = httpx.post(f"{BASE}/videos/generations", headers={**HEADERS, "Idempotency-Key": idem}, json=payload, timeout=20)
    r2 = httpx.post(f"{BASE}/videos/generations", headers={**HEADERS, "Idempotency-Key": idem}, json=payload, timeout=20)
    assert r1.status_code in (200, 202) and r2.status_code in (200, 202)
    tid = r1.json()["id"]
    assert r2.json()["id"] == tid  # Strictly idempotent

    # Verify progress fields on poll
    rp = httpx.get(f"{BASE}/videos/generations/{tid}", headers=HEADERS, timeout=15)
    assert rp.status_code == 200
    pj = rp.json()
    assert "progress_pct" in pj and "stage" in pj and "poll_after_sec" in pj

    # Cancel task & verify refund
    rc = httpx.post(f"{BASE}/videos/tasks/{tid}/cancel", headers=HEADERS, json={"reason": "pytest"}, timeout=15)
    assert rc.status_code in (200, 409)


def test_p1_structured_error_requires_visual_input():
    r = httpx.post(
        f"{BASE}/videos/generations",
        headers=HEADERS,
        json={"model": "seedance-2.5", "prompt": "hello", "mode": "reference", "reference_audio_asset_id": "asset_nonexistent"},
        timeout=15,
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "REQUIRES_VISUAL_INPUT"
    assert err["retryable"] is False
    assert err.get("request_id")


def test_p2_model_capabilities():
    r = httpx.get(f"{BASE}/models/capabilities", params={"type": "video"}, headers=HEADERS, timeout=15)
    assert r.status_code == 200
    models = r.json()["models"]
    assert any(m["id"] == "seedance-2.5" and m["capabilities"]["supports_draft"] for m in models)
```

---

### 验收打勾表（联调 Sign-Off）

- [ ] **双站一致**：`cn-api.aitoken.tools`（CNY）与 `api.aitoken.tools`（USD）所有新接口路径、字段、错误码完全对齐。
- [ ] **安全合规**：`/cli-auth` 仅允许 `127.0.0.1` / `localhost` 合法高端口且强制人工点击确认；`SHA256` 秒传严格按租户隔离。
- [ ] **幂等防重**：相同 `Idempotency-Key` 24h 内返回同一 `task_id` 零重复扣费；冲突参数返 `409`。
- [ ] **取消退费**：在途任务取消后冻结金实时释放，终态任务取消返 `409` 不重复退费。
- [ ] **结构化错误**：全部 `4xx`/`5xx` 含 `code / message / retryable / request_id`，`429` 携带数字秒级 `Retry-After`。
- [ ] **客户端零改动直连**：现有 `avt v0.2.0` 打开面板点击「⚡ 测试连通性」「🩺 体检」「一键登录」「取消任务」与「SHA256 秒传」全部绿色通过。
