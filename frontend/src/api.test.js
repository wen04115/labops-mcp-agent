import assert from 'node:assert/strict'
import test from 'node:test'

import { parseSseBlock } from './api.js'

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
