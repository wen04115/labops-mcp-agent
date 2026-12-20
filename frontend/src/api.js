const API_BASE = import.meta.env?.VITE_API_BASE ?? ''
const TOKEN_KEY = 'labops_access_token'

export function getStoredToken() {
  try {
    return sessionStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function storeToken(token) {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_KEY, token)
    } else {
      sessionStorage.removeItem(TOKEN_KEY)
    }
  } catch {
    // ignore storage failures; login still works in memory.
  }
}

async function errorFromResponse(response) {
  let detail = `HTTP ${response.status}`
  try {
    const body = await response.json()
    if (body?.detail) {
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    }
  } catch {
    // keep HTTP status text
  }
  const error = new Error(detail)
  error.status = response.status
  return error
}

export function parseSseBlock(raw) {
  const eventName = 'message'
  let event = eventName
  const dataLines = []

  for (const rawLine of raw.replace(/\r\n/g, '\n').split('\n')) {
    const line = rawLine.trimEnd()
    if (!line || line.startsWith(':')) {
      continue
    }
    if (line.startsWith('event:')) {
      event = line.slice('event:'.length).trim()
    } else if (line.startsWith('data:')) {
      const value = line.slice('data:'.length)
      dataLines.push(value.startsWith(' ') ? value.slice(1) : value)
    }
  }

  if (dataLines.length === 0) {
    return null
  }

  const dataText = dataLines.join('\n')
  let data = dataText
  try {
    data = JSON.parse(dataText)
  } catch {
    // Keep non-JSON data as text.
  }
  return { event, data }
}

export async function loginUser(username, password, signal) {
  const response = await fetch(`${API_BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
    signal,
  })
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  return response.json()
}

export async function fetchCurrentUser(token, signal) {
  const response = await fetch(`${API_BASE}/api/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
    signal,
  })
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  return response.json()
}

export async function fetchAuditLogs(token, { limit = 50, signal } = {}) {
  const response = await fetch(`${API_BASE}/api/audit-logs?limit=${limit}`, {
    headers: { Authorization: `Bearer ${token}` },
    signal,
  })
  if (!response.ok) {
    throw await errorFromResponse(response)
  }
  return response.json()
}

export async function streamChat(path, payload, onEvent, { token, signal } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    throw await errorFromResponse(response)
  }

  if (!response.body) {
    throw new Error('当前浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { value, done } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const rawBlock = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      const parsed = parseSseBlock(rawBlock)
      if (parsed) {
        onEvent(parsed)
      }
      boundary = buffer.indexOf('\n\n')
    }
  }

  const tail = buffer.trim()
  if (tail) {
    const parsed = parseSseBlock(tail)
    if (parsed) {
      onEvent(parsed)
    }
  }
}
