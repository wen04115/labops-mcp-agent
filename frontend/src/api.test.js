import assert from 'node:assert/strict'
import test from 'node:test'

import { fetchAuditLogs, fetchCurrentUser, parseSseBlock } from './api.js'

test('parses a JSON SSE event', () => {
  const parsed = parseSseBlock(
    'event: approval_required\ndata: {"tool_calls":[{"name":"create_booking"}]}',
  )
  assert.equal(parsed.event, 'approval_required')
  assert.equal(parsed.data.tool_calls[0].name, 'create_booking')
})

test('keeps non-JSON data as text and handles CRLF', () => {
  const parsed = parseSseBlock('event: message\r\ndata: hello\r\n')
  assert.equal(parsed.event, 'message')
  assert.equal(parsed.data, 'hello')
})

test('ignores comments and empty blocks', () => {
  assert.equal(parseSseBlock(': keep-alive'), null)
  assert.equal(parseSseBlock('event: ping'), null)
})

test('fetchCurrentUser sends the bearer token', async () => {
  const originalFetch = globalThis.fetch
  let request
  globalThis.fetch = async (url, options) => {
    request = { url, options }
    return new Response(JSON.stringify({ user: { id: 'u1' } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }
  try {
    const data = await fetchCurrentUser('test-token')
    assert.equal(data.user.id, 'u1')
    assert.equal(request.options.headers.Authorization, 'Bearer test-token')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('fetchAuditLogs uses the audit endpoint and bearer token', async () => {
  const originalFetch = globalThis.fetch
  let request
  globalThis.fetch = async (url, options) => {
    request = { url, options }
    return new Response(JSON.stringify({ scope: 'self', logs: [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })
  }
  try {
    const data = await fetchAuditLogs('audit-token')
    assert.deepEqual(data, { scope: 'self', logs: [] })
    assert.match(request.url, /\/api\/audit-logs\?limit=50$/)
    assert.equal(request.options.headers.Authorization, 'Bearer audit-token')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('fetchCurrentUser exposes a 401 status', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => new Response(
    JSON.stringify({ detail: '未登录或登录凭证已失效' }),
    {
      status: 401,
      headers: { 'Content-Type': 'application/json' },
    },
  )
  try {
    await assert.rejects(fetchCurrentUser('expired'), (error) => {
      assert.equal(error.status, 401)
      assert.match(error.message, /未登录/)
      return true
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})
