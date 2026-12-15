import { describe, expect, it } from 'vitest'

import { applyEvent, EMPTY_CHAT, parseSseBuffer, stateFromRun, type AgentEvent } from './stream'
import { argsTemplate, fromApiSteps, moveStep, newStep, toApiSteps } from './flow-steps'
import { buildSpec, draftFromSpec, DEFAULT_SCHEDULE, looksLikeCron, parseRecipients } from './schedule-spec'

const reduce = (events: AgentEvent[]) => events.reduce(applyEvent, EMPTY_CHAT)

describe('parseSseBuffer', () => {
  it('keeps the unfinished line and skips keepalives and torn JSON', () => {
    const buffer =
      'data: {"type":"user","content":"hi"}\n\n: ping\n\ndata: {not json}\n\ndata: {"type":"done"'
    const { events, rest } = parseSseBuffer(buffer)
    expect(events).toEqual([{ type: 'user', content: 'hi' }])
    expect(rest).toBe('data: {"type":"done"')
  })
})

describe('applyEvent', () => {
  it('pairs a tool result with its call', () => {
    const state = reduce([
      { type: 'user', content: 'search' },
      { type: 'tool_call', id: 'c1', tool: 'web_search', label: 'Web search', args: { query: 'x' } },
      { type: 'tool_result', id: 'c1', tool: 'web_search', ok: true, output: 'found' },
      { type: 'assistant', content: 'Done' },
    ])
    expect(state.items).toHaveLength(3)
    expect(state.items[1]).toMatchObject({ kind: 'tool', status: 'ok', output: 'found', label: 'Web search' })
  })

  it('tracks approvals until they are decided', () => {
    let state = reduce([
      { type: 'approval_required', id: 'c2', approval_id: 'a1', name: 'send_email', label: 'Send email', risk: 'send', args: { to: ['a@example.com'] }, summary: 'Email a@example.com' },
      { type: 'done', status: 'awaiting_approval' },
    ])
    expect(state.status).toBe('awaiting_approval')
    expect(state.pending).toEqual([
      expect.objectContaining({ toolCallId: 'c2', approvalId: 'a1', tool: 'send_email', risk: 'send' }),
    ])
    state = applyEvent(state, { type: 'approval_decided', id: 'c2', approved: false })
    state = applyEvent(state, { type: 'tool_result', id: 'c2', tool: 'send_email', ok: false, denied: true, error: 'declined' })
    expect(state.pending).toEqual([])
    expect(state.items[0]).toMatchObject({ kind: 'tool', status: 'denied' })
  })

  it('reads attachments and errors', () => {
    const state = reduce([
      { type: 'attachment', kind: 'ics', filename: 'meet.ics', ics: 'BEGIN:VCALENDAR' },
      { type: 'attachment', kind: 'email_draft', to: ['a@example.com'], subject: 'S', body: 'B' },
      { type: 'attachment', kind: 'unknown' },
      { type: 'error', message: 'boom' },
    ])
    expect(state.items.map((item) => item.kind)).toEqual(['attachment', 'attachment', 'error'])
    expect(state.status).toBe('error')
  })
})

describe('stateFromRun', () => {
  it('takes pending approvals from the run, not from old events', () => {
    const state = stateFromRun({
      status: 'awaiting_approval',
      events: [
        { type: 'approval_required', id: 'old', name: 'x', label: 'X', risk: 'write' },
        { type: 'approval_required', id: 'c3', name: 'send_email', label: 'Send email', risk: 'send' },
      ],
      approvals: [{ approval_id: 'a3', tool_call_id: 'c3', tool: 'send_email', risk: 'send' }],
    })
    expect(state.pending).toHaveLength(1)
    expect(state.pending[0]).toMatchObject({ toolCallId: 'c3', label: 'Send email', approvalId: 'a3' })
  })
})

describe('flow steps', () => {
  it('serializes prompt and tool steps', () => {
    const prompt = { ...newStep('prompt'), prompt: 'Summarise {{last}}', label: ' Sum ' }
    const tool = { ...newStep('tool'), tool: 'web_search', argsText: '{"query": "{{input}}"}' }
    expect(toApiSteps([prompt, tool])).toEqual({
      steps: [
        { type: 'prompt', label: 'Sum', prompt: 'Summarise {{last}}' },
        { type: 'tool', label: null, tool: 'web_search', args: { query: '{{input}}' } },
      ],
    })
  })

  it('reports the first broken step', () => {
    expect(toApiSteps([newStep('prompt')])).toEqual({ problem: { index: 0, field: 'prompt' } })
    expect(toApiSteps([{ ...newStep('tool'), tool: 't', argsText: '[1]' }])).toEqual({
      problem: { index: 0, field: 'args' },
    })
    expect(toApiSteps([{ ...newStep('tool'), argsText: '{}' }])).toEqual({
      problem: { index: 0, field: 'tool' },
    })
  })

  it('round-trips and reorders', () => {
    const drafts = fromApiSteps([
      { type: 'prompt', prompt: 'a' },
      { type: 'tool', tool: 't', args: { n: 1 } },
    ])
    expect(toApiSteps(drafts)).toEqual({
      steps: [
        { type: 'prompt', label: null, prompt: 'a' },
        { type: 'tool', label: null, tool: 't', args: { n: 1 } },
      ],
    })
    const moved = moveStep(drafts, 1, -1)
    expect(moved.map((step) => step.type)).toEqual(['tool', 'prompt'])
    expect(moveStep(drafts, 0, -1)).toBe(drafts)
  })

  it('builds an argument skeleton from required fields', () => {
    const text = argsTemplate({
      properties: { query: { type: 'string' }, limit: { type: 'integer' }, extra: { type: 'string' } },
      required: ['query', 'limit'],
    })
    expect(JSON.parse(text)).toEqual({ query: '', limit: 0 })
  })
})

describe('schedule spec', () => {
  it('builds each kind', () => {
    expect(buildSpec({ ...DEFAULT_SCHEDULE, kind: 'daily', time: '08:30' })).toEqual({ kind: 'daily', time: '08:30' })
    expect(buildSpec({ ...DEFAULT_SCHEDULE, kind: 'weekly', weekday: 4 })).toEqual({ kind: 'weekly', time: '07:00', weekday: 4 })
    expect(buildSpec({ ...DEFAULT_SCHEDULE, kind: 'interval', minutes: 2 })).toEqual({ kind: 'interval', minutes: 5 })
    expect(buildSpec({ ...DEFAULT_SCHEDULE, kind: 'cron', expr: ' 0  6 * * 1 ' })).toEqual({ kind: 'cron', expr: '0 6 * * 1' })
  })

  it('reads a stored spec back', () => {
    expect(draftFromSpec({ kind: 'daily', time: '09:15' })).toMatchObject({ kind: 'daily', time: '09:15' })
    expect(draftFromSpec({ kind: 'bogus' })).toEqual(DEFAULT_SCHEDULE)
    expect(draftFromSpec(null)).toEqual(DEFAULT_SCHEDULE)
  })

  it('validates cron and parses recipients', () => {
    expect(looksLikeCron('0 7 * * 1')).toBe(true)
    expect(looksLikeCron('0 7 *')).toBe(false)
    expect(parseRecipients('a@example.com, b@example.com\na@example.com;')).toEqual([
      'a@example.com',
      'b@example.com',
    ])
  })
})
