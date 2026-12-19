# LabOps MCP Agent

面向企业研发实验室的设备预约与安全审批 Agent。员工用自然语言查设备、查安全资质、查可用时段；预约、取消和改期属于写操作，Agent 会暂停并请求人工审批，审批通过后才执行。

![LabOps 页面](docs/screenshot.png)

这个项目和 Campus RAG 是两个独立作品：

- RAG 项目侧重检索、生成和评测；
- LabOps 项目侧重 MCP 工具调用、多步任务、失败重试和 HITL 审批。

## 核心能力

- **三个 MCP stdio 服务、九个工具**：
  - 设备目录：`list_equipment`、`get_equipment`
  - 安全资质：`get_user`、`check_eligibility`
  - 预约服务：`list_available_slots`、`list_user_bookings`、`create_booking`、`cancel_booking`、`reschedule_booking`
- **LangGraph 编排**：Agent 根据用户问题调用工具，完成「查设备 → 查资质 → 查时段 → 发起预约」的多步流程。
- **HITL 写操作审批**：`create_booking`、`cancel_booking`、`reschedule_booking` 会触发 LangGraph `interrupt`，前端展示审批卡片；批准后才执行，拒绝则不产生任何写入。
- **失败重试**：工具调用抛异常时自动重试一次，仍失败则把错误返回给 Agent。
- **用户身份注入**：工具节点用服务端状态里的 `user_id` 覆盖模型传入值，模型不能替其他员工预约。
- **会话持久化**：LangGraph 使用 SQLite checkpointer，审批中断后后端重启仍能恢复。
- **SSE 流式界面**：事件流包括 agent 消息、工具调用、工具结果、审批请求和最终快照。
- **企业角色**：研发工程师、高级实验员、EHS 安全管理员，对应不同培训资质。
- **业务规则**：设备维护状态不可预约；缺少安全培训不可预约；预约固定 2 小时；同一设备同一时段不能重复预约；取消和改期检查归属。

## 架构

```mermaid
flowchart TD
    U[浏览器 React 页面] -->|SSE / JSON| A[FastAPI]
    A --> G[LangGraph 图]
    G -->|只读工具| T[工具节点]
    G -->|写工具| P[人工审批 interrupt]
    P -->|批准| T
    P -->|拒绝| R[拒绝节点]
    T --> M1[设备目录 MCP]
    T --> M2[安全资质 MCP]
    T --> M3[预约服务 MCP]
    M1 --> DB[(SQLite)]
    M2 --> DB
    M3 --> DB
    G --> C[(SQLite checkpointer)]
```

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

## 快启动

要求：Python 3.12、Node.js、可用的 OpenAI 兼容模型 API。

### 1. 后端

```powershell
cd D:\codex_create\2026-09-09\ai-python-mcp-labops-agent
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

编辑 `.env`，至少填写：

```text
OPENAI_API_KEY=你的密钥
OPENAI_BASE_URL=https://api.deepseek.com
CHAT_MODEL=deepseek-v4-flash
LABOPS_USER_ID=u1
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

## 可以这样试

在页面里用当前员工 **林晓（u1）** 提问：

1. 查设备
   > 查一下明天荧光显微镜有哪些空闲时段。

2. 触发人工审批
   > 帮我预约明天 12:00 的荧光显微镜，2 小时，用途是预实验。

   Agent 会先检查设备、资质和时段，然后进入审批中断。点击「批准并执行」才会写入预约；点击「拒绝」不会产生预约记录。

3. 检查安全资质
   > 我想预约高速离心机，但不确定有没有资质。

   u1 没有 `centrifuge` 培训资质，Agent 不应发起预约，而应说明缺少的培训资质。

4. 查看预约
   > 帮我看看我的预约记录。

也可以切换成 **陈默（u2）** 或 **周宁（u3）** 体验不同角色。

### 审批界面

![人工审批卡片](docs/approval.png)

审批卡片会同时展示写工具、来源 MCP 服务和实际参数；拒绝后不会产生预约记录。

## API

- `GET /api/health`
- `GET /api/users`：演示员工列表
- `POST /api/chat`：普通 JSON 请求
- `POST /api/chat/stream`：SSE 流式请求
- `POST /api/chat/{thread_id}/resume`：审批恢复
- `POST /api/chat/{thread_id}/resume/stream`：审批恢复的 SSE 版本

请求示例：

```json
{
  "message": "帮我预约明天 12:00 的荧光显微镜，2 小时，用途是预实验。",
  "thread_id": "demo-thread",
  "user_id": "u1"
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

`approval_required` 的 `data` 包含：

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
  config.py         环境配置和写工具名单
  graph.py          LangGraph Agent、HITL、重试和消息处理
  mcp_client.py     三个 MCP stdio 服务的连接
  routes.py         JSON / SSE / 审批恢复 API
  main.py           FastAPI 生命周期和 SQLite checkpointer
mcp_servers/
  db.py             SQLite 数据模型、演示数据、业务规则
  catalog_server.py 设备目录 MCP 服务
  safety_server.py  安全资质 MCP 服务
  booking_server.py 预约 MCP 服务
scripts/
  seed_db.py        初始化或重置演示数据库
tests/
  test_store.py     业务规则
  test_graph.py     LangGraph HITL
  test_routes.py    API 和 SSE
  test_persistence.py 检查点恢复
frontend/
  src/LabOpsApp.jsx 聊天、审批卡片、执行轨迹
  src/api.js        SSE 解析
```

## 边界和限制

- 这是演示系统，没有接入真实登录；`user_id` 由前端选择，生产环境应改为 JWT 或企业 SSO。
- 当前审批由发起员工本人确认，没有多级审批或实验室管理员代审。
- MCP 服务通过 stdio 本地启动；每个工具调用会建立 MCP 会话，暂未做连接池。
- 固定 2 小时预约槽，不支持跨天、重复预约、候补和批量设备。
- 数据使用单机 SQLite；没有做多实例下并发预约的强一致事务。
- 流式界面是 **事件级 SSE**（agent / tool / approval / snapshot），不是逐 Token 文本流。
- 真实生产环境还需要加审计日志、权限、限流、可观测性和数据备份。
