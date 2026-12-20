import { useEffect, useRef, useState } from 'react'

import {
  fetchAuditLogs,
  fetchCurrentUser,
  getStoredToken,
  loginUser,
  storeToken,
  streamChat,
} from './api.js'

const DEMO_ACCOUNTS = [
  { username: 'linxiao', name: '林晓', role: '研发工程师', department: '材料研发部' },
  { username: 'chenmo', name: '陈默', role: '高级实验员', department: '实验室运营部' },
  { username: 'zhouning', name: '周宁', role: 'EHS 安全管理员', department: '安全与合规部' },
]

const TOOL_LABELS = {
  list_equipment: '查询设备列表',
  get_equipment: '查看设备详情',
  get_user: '查询员工信息',
  check_eligibility: '检查安全资质',
  list_available_slots: '查询可用时段',
  list_user_bookings: '查询我的预约',
  create_booking: '新增预约',
  cancel_booking: '取消预约',
  reschedule_booking: '预约改期',
}

const TOOL_SERVERS = {
  list_equipment: '设备目录',
  get_equipment: '设备目录',
  get_user: '安全资质',
  check_eligibility: '安全资质',
  list_available_slots: '预约服务',
  list_user_bookings: '预约服务',
  create_booking: '预约服务',
  cancel_booking: '预约服务',
  reschedule_booking: '预约服务',
}

const SERVER_CLASSES = {
  设备目录: 'server-catalog',
  安全资质: 'server-safety',
  预约服务: 'server-booking',
}

const SERVER_NAMES = ['设备目录', '安全资质', '预约服务']

const SAMPLE_PROMPTS = [
  '帮我查一下明天荧光显微镜有哪些空闲时段。',
  '帮我预约明天 12:00 的荧光显微镜，2 小时，用途是预实验。',
  '我想预约高速离心机，但不确定有没有资质。',
  '帮我看看我的预约记录。',
]

const DEMO_PASSWORD = 'LabOps@2026'

const AUDIT_ACTION_LABELS = {
  'auth.login_succeeded': '登录成功',
  'auth.login_failed': '登录失败',
  'approval.requested': '请求人工审批',
  'approval.approved': '批准写操作',
  'approval.rejected': '拒绝写操作',
  'booking.created': '新增预约',
  'booking.cancelled': '取消预约',
  'booking.rescheduled': '预约改期',
}

const AUDIT_RESOURCE_LABELS = {
  approval: '审批',
  booking: '预约',
}

function auditActionLabel(action) {
  return AUDIT_ACTION_LABELS[action] ?? action
}

function auditTone(action) {
  if (action === 'auth.login_failed' || action === 'approval.rejected') {
    return 'audit-danger'
  }
  if (action === 'booking.created' || action === 'booking.cancelled' || action === 'booking.rescheduled') {
    return 'audit-success'
  }
  if (action === 'approval.requested') {
    return 'audit-warning'
  }
  return 'audit-info'
}

function toolLabel(name) {
  return TOOL_LABELS[name] ?? name
}

function serverInfo(name) {
  const label = TOOL_SERVERS[name] ?? '未知服务'
  return {
    label,
    className: SERVER_CLASSES[label] ?? 'server-unknown',
  }
}

function prettyJson(value) {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function summarizeResult(name, content) {
  let data
  try {
    data = JSON.parse(content)
  } catch {
    return ''
  }
  if (!data || typeof data !== 'object') {
    return ''
  }
  if (data.ok === false) {
    return data.error || '工具执行失败'
  }
  if (name === 'list_equipment') {
    const items = data.items || []
    const names = items.map((item) => item.name).join('、')
    return `设备数量：${data.count ?? items.length}${names ? `；${names}` : ''}`
  }
  if (name === 'get_equipment' && data.equipment) {
    const item = data.equipment
    return `${item.name} · ${item.location} · 需 ${item.required_cert} 资质 · ${item.status}`
  }
  if (name === 'get_user' && data.user) {
    const certs = (data.certifications || []).join('、') || '无'
    return `${data.user.name} · ${data.user.role} · 资质：${certs}`
  }
  if (name === 'check_eligibility') {
    if (data.eligible) {
      return `符合资质：${data.required_cert || '已具备'}`
    }
    const missing = (data.missing_certifications || []).join('、') || '未知'
    return `缺少资质：${missing}`
  }
  if (name === 'list_available_slots') {
    const slots = data.slots || []
    const available = slots.filter((slot) => slot.available).map((slot) => `${slot.start}-${slot.end}`)
    const occupied = slots.filter((slot) => !slot.available).map((slot) => `${slot.start}-${slot.end}`)
    return `${data.date} 空闲：${available.join('、') || '无'}；已占用：${occupied.join('、') || '无'}`
  }
  if (name === 'list_user_bookings') {
    const items = data.items || []
    return `预约数量：${items.length}；${items.map((item) => `${item.booking_date} ${item.start_time}-${item.end_time} ${item.equipment_name}（${item.status}）`).join('；')}`
  }
  if (data.booking) {
    const item = data.booking
    return `${item.id} · ${item.equipment_name} · ${item.booking_date} ${item.start_time}-${item.end_time} · ${item.status}`
  }
  return ''
}

function buildTrace(messages) {
  const items = []
  messages.forEach((message) => {
    if (message.role === 'assistant' && message.tool_calls?.length) {
      message.tool_calls.forEach((call) => {
        items.push({
          kind: 'call',
          name: call.name,
          args: call.args,
          content: message.content,
        })
      })
    }
    if (message.role === 'tool') {
      items.push({
        kind: 'result',
        name: message.name,
        content: message.content,
        status: message.status,
      })
    }
  })
  return items
}

function TraceItem({ item }) {
  if (item.kind === 'info') {
    return (
      <div className="trace-item trace-info">
        <span className="trace-dot" />
        <span>{item.content}</span>
      </div>
    )
  }
  if (item.kind === 'agent') {
    return (
      <div className="trace-item trace-agent">
        <div className="trace-head">
          <span className="trace-kicker">Agent</span>
          <span className="trace-title">准备下一步</span>
        </div>
        {item.content && <p className="trace-text">{item.content}</p>}
        {item.toolCalls?.map((call) => (
          <pre className="trace-code" key={call.id}>
            {toolLabel(call.name)}
            {'\n'}
            {prettyJson(call.args)}
          </pre>
        ))}
      </div>
    )
  }
  const server = serverInfo(item.name)
  if (item.kind === 'call') {
    return (
      <div className="trace-item trace-call">
        <div className="trace-head">
          <div className="trace-head-left">
            <span className="trace-kicker">调用工具</span>
            <span className={`server-tag ${server.className}`}>{server.label}</span>
          </div>
          <span className="trace-title">{toolLabel(item.name)}</span>
        </div>
        <pre className="trace-code">{prettyJson(item.args)}</pre>
      </div>
    )
  }
  const isError = item.status === 'error'
  const summary = summarizeResult(item.name, item.content)
  return (
    <div className={`trace-item trace-result ${isError ? 'trace-error' : ''}`}>
      <div className="trace-head">
        <div className="trace-head-left">
          <span className="trace-kicker">{isError ? '调用失败' : '工具返回'}</span>
          <span className={`server-tag ${server.className}`}>{server.label}</span>
        </div>
        <span className="trace-title">{toolLabel(item.name)}</span>
      </div>
      {summary && <p className="trace-summary">{summary}</p>}
      <details className="trace-details">
        <summary>查看原始返回</summary>
        <pre className="trace-code">{item.content}</pre>
      </details>
    </div>
  )
}

function ChatMessage({ message }) {
  if (message.role === 'user') {
    return <div className="message-row message-user"><div className="bubble bubble-user">{message.content}</div></div>
  }
  if (message.role === 'assistant' && message.content?.trim()) {
    return (
      <div className="message-row message-assistant">
        <div className="agent-mark">A</div>
        <div className="bubble bubble-assistant">
          {message.content}
          {message.tool_calls?.length > 0 && (
            <div className="tool-chips">
              {message.tool_calls.map((call) => (
                <span className="tool-chip" key={call.id}>{toolLabel(call.name)}</span>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }
  return null
}

function ApprovalCard({ approval, disabled, onDecision }) {
  if (!approval) {
    return null
  }
  return (
    <section className="approval-card" aria-label="写操作审批">
      <div className="approval-head">
        <div>
          <span className="approval-pill">人工审批</span>
          <h3>Agent 准备执行写操作</h3>
        </div>
        <span className="approval-user">{approval.user_id}</span>
      </div>
      {approval.message && <p className="approval-message">{approval.message}</p>}
      <div className="approval-actions-list">
        {approval.tool_calls?.map((call, index) => {
          const server = serverInfo(call.name)
          return (
            <div className="approval-action" key={`${call.name}-${index}`}>
              <div className="approval-action-head">
                <span className="tool-name-group">
                  <span>{toolLabel(call.name)}</span>
                  <span className={`server-tag ${server.className}`}>{server.label}</span>
                </span>
                <span className="approval-action-name">{call.name}</span>
              </div>
              <pre>{prettyJson(call.args)}</pre>
            </div>
          )
        })}
      </div>
      <p className="approval-warning">批准后会写入实验室预约数据；拒绝不会执行任何写操作。</p>
      <div className="approval-buttons">
        <button
          type="button"
          className="button button-approve"
          disabled={disabled}
          onClick={() => onDecision(true)}
        >
          批准并执行
        </button>
        <button
          type="button"
          className="button button-reject"
          disabled={disabled}
          onClick={() => onDecision(false)}
        >
          拒绝
        </button>
      </div>
    </section>
  )
}

function AuditItem({ log }) {
  const details = log.details && typeof log.details === 'object' ? log.details : null
  const toolCalls = Array.isArray(details?.tool_calls) ? details.tool_calls : []
  const actor = log.actor_name || log.actor_username || log.actor_user_id || '未知员工'
  const shortResourceId = log.resource_id?.length > 18
    ? `${log.resource_id.slice(0, 8)}…`
    : log.resource_id
  const resource = shortResourceId
    ? `${AUDIT_RESOURCE_LABELS[log.resource_type] ?? log.resource_type ?? ''} ${shortResourceId}`
    : ''
  const failed = log.result === 'failure'

  return (
    <div className={`audit-item ${auditTone(log.action)}`}>
      <div className="audit-head">
        <span className="audit-action">{auditActionLabel(log.action)}</span>
        <span className={`audit-result ${failed ? 'audit-result-failed' : ''}`}>
          {failed ? '失败' : '成功'}
        </span>
      </div>
      <div className="audit-meta">
        <span>{actor}</span>
        {resource && <span>· {resource}</span>}
      </div>
      <div className="audit-time">{log.created_at_display || log.created_at}</div>
      {toolCalls.length > 0 && (
        <div className="audit-tools">
          {toolCalls.map((call, index) => (
            <span className="tool-chip" key={`${call.name}-${index}`}>
              {toolLabel(call.name)}
            </span>
          ))}
        </div>
      )}
      {log.thread_id && (
        <div className="audit-thread">会话 {log.thread_id.slice(0, 8)}</div>
      )}
      {details && (
        <details className="trace-details">
          <summary>查看详情</summary>
          <pre className="trace-code">{prettyJson(details)}</pre>
        </details>
      )}
    </div>
  )
}

function LoginView({ onLogin, externalError }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event) {
    event.preventDefault()
    if (busy || !username.trim() || !password) {
      return
    }
    setBusy(true)
    setError('')
    try {
      const data = await loginUser(username.trim(), password)
      onLogin(data)
    } catch (loginFailure) {
      setError(loginFailure.message || '登录失败，请检查用户名和密码')
      setBusy(false)
    }
  }

  function fillAccount(account) {
    setUsername(account.username)
    setPassword(DEMO_PASSWORD)
    setError('')
  }

  return (
    <div className="login-screen">
      <section className="login-card">
        <div className="login-brand">
          <div className="brand-mark">L</div>
          <div>
            <div className="brand-name">LabOps</div>
            <div className="brand-subtitle">企业研发实验室</div>
          </div>
        </div>
        <div className="login-kicker">员工登录</div>
        <h1 className="login-title">进入实验室助手</h1>
        <p className="login-copy">
          登录后以真实员工身份查询设备、预约设备并提交人工审批。
        </p>
        <form className="login-form" onSubmit={submit}>
          <label className="field">
            <span className="field-label">用户名</span>
            <input
              className="login-input"
              value={username}
              autoComplete="username"
              placeholder="例如 linxiao"
              disabled={busy}
              onChange={(event) => setUsername(event.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-label">密码</span>
            <input
              className="login-input"
              type="password"
              value={password}
              autoComplete="current-password"
              placeholder="请输入密码"
              disabled={busy}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {(error || externalError) && (
            <div className="login-error">{error || externalError}</div>
          )}
          <button
            type="submit"
            className="button button-primary login-submit"
            disabled={busy || !username.trim() || !password}
          >
            {busy ? '登录中…' : '登录'}
          </button>
        </form>

        <div className="demo-accounts">
          <div className="demo-accounts-title">演示账号 · 密码 {DEMO_PASSWORD}</div>
          {DEMO_ACCOUNTS.map((account) => (
            <button
              type="button"
              className="demo-account"
              key={account.username}
              disabled={busy}
              onClick={() => fillAccount(account)}
            >
              <span className="demo-account-name">{account.name}</span>
              <span className="demo-account-meta">
                {account.role} · {account.department}
              </span>
              <span className="demo-account-user">{account.username}</span>
            </button>
          ))}
        </div>
        <p className="login-foot">
          演示环境账号；生产环境应接入企业 SSO 或受控账号体系。
        </p>
      </section>
    </div>
  )
}

export default function LabOpsApp() {
  const [token, setToken] = useState(() => getStoredToken())
  const [currentUser, setCurrentUser] = useState(null)
  const [authChecking, setAuthChecking] = useState(Boolean(token))
  const [threadId, setThreadId] = useState(null)
  const [messages, setMessages] = useState([])
  const [trace, setTrace] = useState([])
  const [approval, setApproval] = useState(null)
  const [isStreaming, setIsStreaming] = useState(false)
  const [input, setInput] = useState('')
  const [error, setError] = useState('')
  const [asideTab, setAsideTab] = useState('trace')
  const [auditLogs, setAuditLogs] = useState([])
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditError, setAuditError] = useState('')
  const [auditScope, setAuditScope] = useState('self')
  const scrollRef = useRef(null)

  const visibleMessages = messages.filter(
    (message) => message.role === 'user'
      || (message.role === 'assistant' && message.content?.trim()),
  )
  const statusText = isStreaming
    ? 'Agent 执行中'
    : approval
      ? '等待人工审批'
      : '就绪'

  useEffect(() => {
    if (!token) {
      return undefined
    }
    const controller = new AbortController()
    fetchCurrentUser(token, controller.signal)
      .then((data) => {
        setCurrentUser(data.user)
        setAuthChecking(false)
      })
      .catch((requestError) => {
        if (requestError.name === 'AbortError') {
          return
        }
        storeToken('')
        setToken('')
        setCurrentUser(null)
        setAuthChecking(false)
      })
    return () => controller.abort()
  }, [token])

  useEffect(() => {
    const node = scrollRef.current
    if (node) {
      node.scrollTop = node.scrollHeight
    }
  }, [messages, trace, approval, isStreaming])

  function appendTrace(item) {
    setTrace((current) => [...current, item])
  }

  function applyEvent({ event, data }) {
    if (event === 'start') {
      appendTrace({
        kind: 'info',
        content: 'Agent 已接入 MCP 工具，开始执行。',
      })
    } else if (event === 'agent') {
      const message = data.message
      appendTrace({
        kind: 'agent',
        content: message?.content ?? '',
        toolCalls: message?.tool_calls ?? [],
      })
    } else if (event === 'tool') {
      const message = data.message
      appendTrace({
        kind: 'result',
        name: message?.name,
        content: message?.content ?? '',
        status: message?.status,
      })
    } else if (event === 'approval_required') {
      setApproval(data)
    } else if (event === 'snapshot') {
      setMessages(data.messages ?? [])
      setApproval(data.approval ?? null)
      setTrace(buildTrace(data.messages ?? []))
    } else if (event === 'error') {
      setError(data.message || 'Agent 执行失败，请稍后重试')
    }
  }

  async function runStream(path, payload) {
    setIsStreaming(true)
    setError('')
    try {
      await streamChat(path, payload, applyEvent, { token })
    } catch (streamError) {
      if (streamError.status === 401) {
        expireSession()
        return
      }
      setError(streamError.message || '请求失败，请检查后端服务')
    } finally {
      setIsStreaming(false)
    }
  }

  async function sendMessage(text = input) {
    const content = text.trim()
    if (!content || isStreaming || approval) {
      return
    }
    const activeThread = threadId ?? crypto.randomUUID().replaceAll('-', '')
    setThreadId(activeThread)
    setAsideTab('trace')
    setInput('')
    setTrace([])
    setApproval(null)
    setError('')
    setMessages((current) => [...current, { role: 'user', content }])
    await runStream('/api/chat/stream', {
      message: content,
      thread_id: activeThread,
    })
  }

  async function decideApproval(approved) {
    if (!approval || !threadId || isStreaming) {
      return
    }
    setAsideTab('trace')
    setApproval(null)
    setTrace([])
    await runStream(`/api/chat/${threadId}/resume/stream`, { approved })
  }

  function clearConversation() {
    setThreadId(null)
    setMessages([])
    setTrace([])
    setApproval(null)
    setInput('')
    setError('')
    setAsideTab('trace')
    setAuditLogs([])
    setAuditError('')
    setAuditScope('self')
  }

  async function loadAudit() {
    if (!token) {
      return
    }
    setAuditLoading(true)
    setAuditError('')
    try {
      const data = await fetchAuditLogs(token)
      setAuditLogs(data.logs ?? [])
      setAuditScope(data.scope ?? 'self')
    } catch (auditFailure) {
      if (auditFailure.status === 401) {
        expireSession()
        return
      }
      setAuditError(auditFailure.message || '审计日志加载失败')
    } finally {
      setAuditLoading(false)
    }
  }

  function selectAside(nextTab) {
    setAsideTab(nextTab)
    if (nextTab === 'audit') {
      loadAudit()
    }
  }

  function resetConversation() {
    if (isStreaming || approval) {
      return
    }
    clearConversation()
  }

  function handleAuthenticated(data) {
    storeToken(data.access_token)
    setToken(data.access_token)
    setCurrentUser(data.user)
    setAuthChecking(false)
    clearConversation()
  }

  function expireSession() {
    storeToken('')
    setToken('')
    setCurrentUser(null)
    setAuthChecking(false)
    clearConversation()
    setError('登录已过期，请重新登录')
  }

  function handleLogout() {
    if (isStreaming || approval) {
      return
    }
    storeToken('')
    setToken('')
    setCurrentUser(null)
    setAuthChecking(false)
    clearConversation()
  }

  function submit(event) {
    event.preventDefault()
    sendMessage()
  }

  if (authChecking) {
    return (
      <div className="auth-screen">
        <div className="auth-loading">正在验证登录状态…</div>
      </div>
    )
  }

  if (!currentUser) {
    return <LoginView onLogin={handleAuthenticated} externalError={error} />
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">L</div>
          <div>
            <div className="brand-name">LabOps</div>
            <div className="brand-subtitle">企业研发实验室 · 设备预约与安全审批</div>
          </div>
        </div>
        <div className="topbar-actions">
          <div className="current-user">
            <span className="user-avatar">{currentUser.name?.slice(0, 1) || '?'}</span>
            <div>
              <div className="current-user-name">{currentUser.name}</div>
              <div className="current-user-meta">
                {currentUser.role} · {currentUser.department}
              </div>
            </div>
          </div>
          <button
            type="button"
            className="button button-ghost"
            disabled={isStreaming || Boolean(approval)}
            onClick={resetConversation}
          >
            新对话
          </button>
          <button
            type="button"
            className="button button-ghost"
            disabled={isStreaming || Boolean(approval)}
            onClick={handleLogout}
          >
            退出登录
          </button>
        </div>
      </header>

      <main className="workspace">
        <section className="chat-panel">
          <div className="panel-heading">
            <div>
              <h2>实验室助手</h2>
              <p>查设备、查资质、查时段，写操作提交人工审批。</p>
            </div>
            <span className={`status-pill status-${isStreaming ? 'running' : approval ? 'approval' : 'ready'}`}>
              <span className="status-dot" />
              {statusText}
            </span>
          </div>

          <div className="chat-scroll" ref={scrollRef}>
            {visibleMessages.length === 0 && !isStreaming && !approval && (
              <div className="welcome-card">
                <div className="welcome-kicker">企业研发实验室</div>
                <h1>今天想预约哪台设备？</h1>
                <p>
                  先帮我检查设备状态、安全培训和可用时段，确认后再让我审批。
                  写操作不会自动执行。
                </p>
                <div className="prompt-grid">
                  {SAMPLE_PROMPTS.map((prompt) => (
                    <button
                      type="button"
                      className="prompt-chip"
                      key={prompt}
                      onClick={() => sendMessage(prompt)}
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="message-list">
              {visibleMessages.map((message, index) => (
                <ChatMessage key={`${message.role}-${index}`} message={message} />
              ))}
              {isStreaming && (
                <div className="message-row message-assistant">
                  <div className="agent-mark">A</div>
                  <div className="bubble bubble-assistant typing-bubble">
                    Agent 正在调用 MCP 工具或生成回复
                    <span className="typing-dots"><i /><i /><i /></span>
                  </div>
                </div>
              )}
            </div>

            <ApprovalCard
              approval={approval}
              disabled={isStreaming}
              onDecision={decideApproval}
            />
            {error && <div className="error-banner">{error}</div>}
          </div>

          <form className="composer" onSubmit={submit}>
            <textarea
              rows={2}
              value={input}
              disabled={isStreaming || Boolean(approval)}
              placeholder={approval ? '请先处理上面的审批' : '描述你想预约的设备、日期或用途…'}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  sendMessage()
                }
              }}
            />
            <button
              type="submit"
              className="button button-primary"
              disabled={isStreaming || Boolean(approval) || !input.trim()}
            >
              {isStreaming ? '执行中…' : '发送'}
            </button>
          </form>
          <div className="composer-foot">
            <span>当前员工身份来自登录凭证，模型不能伪造用户。</span>
            <span>MCP + LangGraph · SSE</span>
          </div>
        </section>

        <aside className="trace-panel">
          <div className="panel-heading trace-heading">
            <div>
              <h2>{asideTab === 'trace' ? '执行轨迹' : '审计日志'}</h2>
              <p>
                {asideTab === 'trace'
                  ? 'Agent 与三个 MCP 服务的调用记录'
                  : '登录、审批和写操作的持久化记录'}
              </p>
            </div>
            <span className="trace-count">
              {asideTab === 'trace' ? trace.length : auditLogs.length}
            </span>
          </div>
          <div className="aside-tabs" role="tablist" aria-label="右侧记录面板">
            <button
              type="button"
              role="tab"
              aria-selected={asideTab === 'trace'}
              className={`aside-tab ${asideTab === 'trace' ? 'aside-tab-active' : ''}`}
              onClick={() => selectAside('trace')}
            >
              执行轨迹
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={asideTab === 'audit'}
              className={`aside-tab ${asideTab === 'audit' ? 'aside-tab-active' : ''}`}
              onClick={() => selectAside('audit')}
            >
              审计日志
            </button>
          </div>

          {asideTab === 'trace' ? (
            <>
              <div className="trace-scroll">
                {trace.length === 0 ? (
                  <div className="trace-empty">
                    发送消息后，这里会显示设备查询、资质检查、时段查询和写操作审批过程。
                  </div>
                ) : (
                  trace.map((item, index) => (
                    <TraceItem key={`${item.kind}-${index}`} item={item} />
                  ))
                )}
              </div>
              <div className="trace-foot">
                {SERVER_NAMES.map((name) => (
                  <div key={name}><span className={`mcp-dot ${SERVER_CLASSES[name]}`} />{name}</div>
                ))}
                <span className="thread-meta">
                  {threadId ? `会话 ${threadId.slice(0, 8)}` : '新会话'}
                </span>
              </div>
            </>
          ) : (
            <>
              <div className="trace-scroll audit-scroll">
                {auditError && <div className="error-banner">{auditError}</div>}
                {auditLoading ? (
                  <div className="audit-empty">正在加载审计日志…</div>
                ) : auditLogs.length === 0 ? (
                  <div className="audit-empty">
                    暂无审计记录。登录、审批和预约操作会记录在这里。
                  </div>
                ) : (
                  auditLogs.map((log) => <AuditItem key={log.id} log={log} />)
                )}
              </div>
              <div className="trace-foot audit-foot">
                <span>{auditScope === 'all' ? '范围：全部员工' : '范围：仅本人'}</span>
                <button
                  type="button"
                  className="button button-ghost audit-refresh"
                  disabled={auditLoading}
                  onClick={loadAudit}
                >
                  {auditLoading ? '加载中…' : '刷新'}
                </button>
              </div>
            </>
          )}
        </aside>
      </main>
    </div>
  )
}
