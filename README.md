# LabOps MCP Agent

面向企业研发实验室的设备预约与安全审批 Agent。员工先登录，再用自然语言查设备、查安全资质、查可用时段；预约、取消和改期属于写操作，Agent 会暂停并请求人工审批，审批通过后才执行。

![LabOps 登录后页面](docs/screenshot.png)

这个项目和 Campus RAG 是两个独立作品：

- RAG 项目侧重检索、生成和评测；
- LabOps 项目侧重 MCP 工具调用、JWT 身份、人工审批和审计日志。

## 技术栈

- 后端：Python 3.12、FastAPI、Uvicorn、Pydantic
- Agent：LangChain、LangGraph、OpenAI 兼容模型接口
- 工具：MCP SDK（stdio）、`langchain-mcp-adapters`
- 身份：PyJWT（HS256）、pwdlib + Argon2 密码哈希
- 数据：SQLite（用户、设备、资质、预约、审计日志）+ SQLite LangGraph checkpointer
- 前端：React 19、Vite、JavaScript/JSX、原生 CSS
- 流式：SSE 事件流
- 测试：unittest、Node test、ESLint、Vite build

## 核心能力

- **JWT 登录**：用户名密码登录，服务端签发 Bearer JWT；聊天、审批、审计接口全部需要登录身份。
- **接口鉴权与会话归属**：员工身份从 JWT 获取，不能通过请求体伪造；员工只能继续或审批自己的会话。
- **三个 MCP stdio 服务、九个工具**：
  - 设备目录：`list_equipment`、`get_equipment`
  - 安全资质：`get_user`、`check_eligibility`
  - 预约服务：`list_available_slots`、`list_user_bookings`、`create_booking`、`cancel_booking`、`reschedule_booking`
- **LangGraph 编排**：Agent 根据用户问题调用工具，完成「查设备 → 查资质 → 查时段 → 写操作审批」的多步流程。
- **HITL 写操作审批**：`create_booking`、`cancel_booking`、`reschedule_booking` 触发 LangGraph `interrupt`；前端展示审批卡片，批准后才执行，拒绝不产生写入。
- **审计日志**：持久化记录登录成功/失败、审批请求、批准/拒绝、预约新增/取消/改期；普通员工看本人日志，EHS 安全管理员看全部。
- **失败重试**：工具调用抛异常时自动重试一次，仍失败则把错误返回给 Agent。
- **用户身份注入**：工具节点用服务端状态里的 `user_id` 覆盖模型传入值，模型不能替其他员工预约。
- **会话持久化**：LangGraph 使用 SQLite checkpointer，审批中断后后端重启仍能恢复。
- **SSE 流式界面**：事件流包括 agent 消息、工具调用、工具结果、审批请求和最终快照。
- **企业角色**：研发工程师、高级实验员、EHS 安全管理员，对应不同培训资质。
- **业务规则**：设备维护状态不可预约；缺少安全培训不可预约；预约固定 2 小时；同一设备同一时段不能重复预约；取消和改期检查归属。

## 架构

![LabOps 架构图](docs/architecture.png)

<details>
<summary>图片加载失败时展开 Mermaid 备用图</summary>

```mermaid
flowchart TD
    U[浏览器 React 页面] -->|Bearer JWT / SSE| A[FastAPI]
    A --> AU[JWT 认证 / 会话归属校验]
    A --> G[LangGraph 图]
    G -->|只读工具| T[工具节点]
    G -->|写工具| P[人工审批 interrupt]
    P -->|批准| T
    P -->|拒绝| R[拒绝节点]
    T --> M1[设备目录 MCP]
    T --> M2[安全资质 MCP]
    T --> M3[预约服务 MCP]
    M1 --> DB[(SQLite 业务库)]
    M2 --> DB
    M3 --> DB
    M3 -->|写操作审计| AUD[(audit_logs)]
    A -->|登录/审批审计| AUD
    AU --> DB
    G --> C[(SQLite checkpointer)]
```

</details>

### 图结构

```text
START → agent
agent → 没有工具调用 → END
agent → 有 create_booking/cancel_booking/reschedule_booking → approval
agent → 只有只读工具 → tools
approval → 批准 → tools
approval → 拒绝 → rejected → agent
tools → agent
```

审批中断使用 LangGraph `interrupt`；当前审批会暂停整个工具批次，避免同一轮只执行一部分写操作。

## 快速启动

要求：Python 3.12、Node.js、可用的 OpenAI 兼容模型 API。

### 1. 后端

```powershell
cd D:\codex_create\2026-09-09\ai-python-mcp-labops-agent
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

编辑 `.env`：

```env
OPENAI_API_KEY=你的密钥
OPENAI_BASE_URL=https://api.deepseek.com
CHAT_MODEL=deepseek-v4-flash
JWT_SECRET_KEY=本地随机生成的至少32字节密钥
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30
```

生成 JWT 密钥：

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

初始化演示数据库：

```powershell
python scripts/seed_db.py --reset
```

启动后端：

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

后端会启动三个 MCP stdio 服务，并加载 SQLite 检查点。

### 2. 前端

另开一个终端：

```powershell
cd D:\codex_create\2026-09-09\ai-python-mcp-labops-agent\frontend
npm install
npm run dev
```

打开 `http://127.0.0.1:5174`。Vite 会把 `/api` 代理到 `127.0.0.1:8010`。

## 登录与演示账号

页面未登录时会先显示登录页。

![登录页](docs/login.png)

演示账号密码均为 `LabOps@2026`：

| 用户名 | 员工 | 角色 | 部门 |
|---|---|---|---|
| `linxiao` | 林晓 | 研发工程师 | 材料研发部 |
| `chenmo` | 陈默 | 高级实验员 | 实验室运营部 |
| `zhouning` | 周宁 | EHS 安全管理员 | 安全与合规部 |

登录后，顶部显示当前员工，并提供「新对话」和「退出登录」。退出后换另一个演示账号登录，即可体验不同角色。

## 可以这样试

1. 查设备
   > 查一下明天荧光显微镜有哪些空闲时段。

2. 触发人工审批
   > 帮我预约明天 12:00 的荧光显微镜，2 小时，用途是预实验。

   Agent 会先检查设备、资质和时段，然后进入审批中断。点击「批准并执行」才会写入预约；点击「拒绝」不会产生预约记录。

3. 检查安全资质
   > 我想预约高速离心机，但不确定有没有资质。

   林晓没有 `centrifuge` 培训资质，Agent 不应发起预约，而应说明缺少的培训资质。

4. 查看预约
   > 帮我看看我的预约记录。

### 审批界面

![人工审批卡片](docs/approval.png)

审批卡片会同时展示写工具、来源 MCP 服务和实际参数；拒绝后不会产生预约记录。

### 执行轨迹与审计日志

![审计日志](docs/audit.png)

右侧面板有两个 Tab：

- **执行轨迹**：展示当前对话中 Agent 调用了哪些 MCP 工具、调用参数和返回摘要
- **审计日志**：展示持久化的登录、审批和预约写操作记录

审计日志不是执行轨迹的简单展示：

- 执行轨迹用于观察 Agent 的推理过程
- 审计日志用于回答「谁在什么时候批准或执行了什么操作」

普通员工只能看到自己的审计日志；EHS 安全管理员可以看到全部员工的操作记录。

## API

公开接口：

- `GET /api/health`
- `POST /api/auth/login`：用户名密码登录，返回 `access_token` 和当前员工信息

需要登录的接口（请求头 `Authorization: Bearer <token>`）：

- `GET /api/auth/me`：当前登录员工
- `POST /api/chat`：普通 JSON 请求
- `POST /api/chat/stream`：SSE 流式请求
- `POST /api/chat/{thread_id}/resume`：审批恢复
- `POST /api/chat/{thread_id}/resume/stream`：审批恢复的 SSE 版本
- `GET /api/audit-logs?limit=50`：审计日志。普通员工仅本人，EHS 安全管理员为全部

登录：

```json
POST /api/auth/login
{
  "username": "linxiao",
  "password": "LabOps@2026"
}
```

聊天请求不再接收 `user_id`，身份来自 JWT：

```json
{
  "message": "帮我预约明天 12:00 的荧光显微镜，2 小时，用途是预实验。",
  "thread_id": "demo-thread"
}
```

审批恢复：

```json
{
  "approved": true
}
```

SSE 事件类型：

```text
start → agent / tool → approval_required → snapshot → done
```

`approval_required` 的 `data` 包含服务端根据登录身份生成的待审批参数：

```json
{
  "type": "approval_required",
  "user_id": "u1",
  "message": "……",
  "tool_calls": [
    {
      "name": "create_booking",
      "args": {
        "user_id": "u1",
        "equipment_id": "eq-microscope",
        "booking_date": "2026-12-20",
        "start_time": "12:00",
        "purpose": "预实验"
      }
    }
  ]
}
```

## 测试

后端：

```powershell
python tests/run_unit.py
```

当前覆盖：

- 设备、资质、维护状态、时段冲突
- 预约、取消、改期、归属和状态校验
- 安全工具直接执行
- 写工具审批、拒绝、用户注入
- 工具失败重试
- SSE 审批和完成事件
- SQLite checkpointer 重启后恢复待审批状态
- JWT 登录、`/api/auth/me`、未登录 401
- 请求体伪造 `user_id` 无效
- 跨用户恢复会话被拒绝
- 登录失败/成功审计、审批审计、预约写操作审计
- 普通员工审计范围与 EHS 全量审计范围

前端：

```powershell
cd frontend
npm run lint
npm test
npm run build
```

## 目录

```text
app/
  auth.py            登录、当前用户和鉴权依赖
  security.py        密码哈希、JWT 签发和解码
  audit.py           审计日志写入和查询封装
  config.py          环境配置和写工具名单
  graph.py           LangGraph Agent、HITL、重试和消息处理
  mcp_client.py      三个 MCP stdio 服务的连接
  routes.py          JSON / SSE / 审批恢复 / 审计 API
  main.py            FastAPI 生命周期和 SQLite checkpointer
mcp_servers/
  db.py              SQLite 数据模型、演示数据、业务规则和审计写入
  catalog_server.py  设备目录 MCP 服务
  safety_server.py   安全资质 MCP 服务
  booking_server.py  预约 MCP 服务
scripts/
  seed_db.py         初始化或重置演示数据库
tests/
  test_auth.py       登录、JWT、接口鉴权和登录审计
  test_store.py      业务规则和预约写操作审计
  test_graph.py      LangGraph HITL
  test_routes.py     API、SSE、会话归属和审批/审计
  test_persistence.py 检查点恢复
frontend/
  src/LabOpsApp.jsx  登录、聊天、审批卡片、执行轨迹、审计日志
  src/api.js         SSE 解析、JWT 请求和审计 API
```

## 边界和限制

- 当前是演示账号 + JWT 登录；未开放注册，没有 refresh token，也未接企业 SSO。生产环境应使用企业身份系统或受控账号管理。
- 前端把 JWT 放在 `sessionStorage`；生产环境建议使用 HttpOnly、Secure Cookie 或 BFF 方案。
- 审计日志记录登录、审批和预约写操作，不记录全部只读查询；也没有做日志防篡改、归档和导出。
- 当前审批由发起员工本人确认，没有多级审批或实验室管理员代审。
- MCP 服务通过 stdio 本地启动；每次工具调用会建立 MCP 会话，暂未做连接池。
- 固定 2 小时预约槽，不支持跨天、重复预约、候补和批量设备。
- 数据使用单机 SQLite；没有做多实例下并发预约的强一致事务。
- 流式界面是**事件级 SSE**（agent / tool / approval / snapshot），不是逐 Token 文本流。
- 真实生产环境还需要限流、可观测性、审计归档和备份。
