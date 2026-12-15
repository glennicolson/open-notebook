/**
 * Agent conversation events: SSE parsing and the reducer that turns the
 * event list (stored on the run, or streamed live) into what the chat shows.
 *
 * Events come from `open_notebook/agents/runner.py`: user, assistant,
 * tool_call, tool_result, approval_required, approval_decided, attachment,
 * error and done.
 */

export interface AgentEvent {
  type: string
  [key: string]: unknown
}

export interface PendingApproval {
  toolCallId: string
  approvalId?: string
  tool: string
  label: string
  risk: string
  summary: string
  args: Record<string, unknown>
}

export type AgentAttachment =
  | { kind: 'ics'; filename: string; ics: string; uid?: string }
  | { kind: 'email_draft'; to: string[]; subject: string; body: string }
  | { kind: 'screenshot'; url: string; png_base64: string }
  | { kind: 'note'; id: string; title: string; notebook_id?: string }
  | { kind: 'artifact'; id: string; title: string; notebook_id?: string }
  | { kind: 'chart'; name: string; title: string; png_base64: string }

export type ChatItem =
  | { kind: 'user'; text: string }
  | { kind: 'assistant'; text: string }
  | {
      kind: 'tool'
      id: string
      tool: string
      label: string
      args: Record<string, unknown>
      status: 'running' | 'ok' | 'failed' | 'denied'
      output?: string
      error?: string
    }
  | { kind: 'attachment'; attachment: AgentAttachment }
  | { kind: 'error'; text: string }

export interface ChatState {
  items: ChatItem[]
  pending: PendingApproval[]
  status: string
}

export const EMPTY_CHAT: ChatState = { items: [], pending: [], status: 'idle' }

const str = (value: unknown): string => (typeof value === 'string' ? value : '')

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}

/**
 * Split an SSE buffer into complete `data:` events and the unfinished rest.
 * Incomplete lines stay in the buffer; frames that are not JSON (keepalive
 * comments, a torn line) are skipped.
 */
export function parseSseBuffer(buffer: string): { events: AgentEvent[]; rest: string } {
  const lines = buffer.split('\n')
  const rest = lines.pop() ?? ''
  const events: AgentEvent[] = []
  for (const raw of lines) {
    const line = raw.trimEnd()
    if (!line.startsWith('data:')) continue
    try {
      const parsed = JSON.parse(line.slice(5).trim())
      if (parsed && typeof parsed === 'object' && typeof parsed.type === 'string') {
        events.push(parsed as AgentEvent)
      }
    } catch {
      // Not a complete JSON frame: ignore.
    }
  }
  return { events, rest }
}

function toAttachment(event: AgentEvent): AgentAttachment | null {
  if (event.kind === 'ics' && typeof event.ics === 'string') {
    return { kind: 'ics', filename: str(event.filename) || 'event.ics', ics: event.ics, uid: str(event.uid) }
  }
  if (event.kind === 'email_draft') {
    const to = Array.isArray(event.to) ? event.to.map(String) : []
    return { kind: 'email_draft', to, subject: str(event.subject), body: str(event.body) }
  }
  if (event.kind === 'screenshot' && typeof event.png_base64 === 'string') {
    return { kind: 'screenshot', url: str(event.url), png_base64: event.png_base64 }
  }
  if (event.kind === 'note' && typeof event.id === 'string') {
    return { kind: 'note', id: event.id, title: str(event.title), notebook_id: str(event.notebook_id) || undefined }
  }
  if (event.kind === 'artifact' && typeof event.id === 'string') {
    return { kind: 'artifact', id: event.id, title: str(event.title), notebook_id: str(event.notebook_id) || undefined }
  }
  if (event.kind === 'chart' && typeof event.png_base64 === 'string') {
    return { kind: 'chart', name: str(event.name), title: str(event.title), png_base64: event.png_base64 }
  }
  return null
}

export function applyEvent(state: ChatState, event: AgentEvent): ChatState {
  switch (event.type) {
    case 'user':
      return { ...state, status: 'running', items: [...state.items, { kind: 'user', text: str(event.content) }] }
    case 'assistant':
      return { ...state, items: [...state.items, { kind: 'assistant', text: str(event.content) }] }
    case 'tool_call':
      return {
        ...state,
        items: [
          ...state.items,
          {
            kind: 'tool',
            id: str(event.id),
            tool: str(event.tool),
            label: str(event.label) || str(event.tool),
            args: record(event.args),
            status: 'running',
          },
        ],
      }
    case 'tool_result': {
      const id = str(event.id)
      const status: 'ok' | 'failed' | 'denied' = event.denied ? 'denied' : event.ok ? 'ok' : 'failed'
      const update = {
        status,
        output: str(event.output) || undefined,
        error: str(event.error) || undefined,
      }
      const index = state.items.findIndex((item) => item.kind === 'tool' && item.id === id)
      if (index === -1) {
        const tool = str(event.tool)
        return {
          ...state,
          items: [...state.items, { kind: 'tool', id, tool, label: tool, args: {}, ...update }],
        }
      }
      const items = state.items.slice()
      items[index] = { ...(items[index] as Extract<ChatItem, { kind: 'tool' }>), ...update }
      return { ...state, items }
    }
    case 'approval_required': {
      const approval: PendingApproval = {
        toolCallId: str(event.id),
        approvalId: str(event.approval_id) || undefined,
        tool: str(event.name),
        label: str(event.label) || str(event.name),
        risk: str(event.risk),
        summary: str(event.summary),
        args: record(event.args),
      }
      const pending = state.pending.filter((item) => item.toolCallId !== approval.toolCallId)
      return { ...state, status: 'awaiting_approval', pending: [...pending, approval] }
    }
    case 'approval_decided':
      return { ...state, pending: state.pending.filter((item) => item.toolCallId !== str(event.id)) }
    case 'attachment': {
      const attachment = toAttachment(event)
      return attachment ? { ...state, items: [...state.items, { kind: 'attachment', attachment }] } : state
    }
    case 'error':
      return { ...state, status: 'error', items: [...state.items, { kind: 'error', text: str(event.message) }] }
    case 'done':
      return { ...state, status: str(event.status) || 'idle' }
    default:
      return state
  }
}

export interface StoredApproval {
  approval_id: string
  tool_call_id: string
  tool: string
  risk: string
  args?: Record<string, unknown>
  summary?: string
}

/** The chat as stored on a run: its events, and the approvals still open. */
export function stateFromRun(run: {
  status: string
  events?: Record<string, unknown>[] | null
  approvals?: StoredApproval[] | null
}): ChatState {
  let state = EMPTY_CHAT
  for (const event of run.events ?? []) {
    if (typeof event.type === 'string') state = applyEvent(state, event as AgentEvent)
  }
  const pending = (run.approvals ?? []).map((approval) => ({
    toolCallId: approval.tool_call_id,
    approvalId: approval.approval_id,
    tool: approval.tool,
    label:
      state.pending.find((item) => item.toolCallId === approval.tool_call_id)?.label || approval.tool,
    risk: approval.risk,
    summary: approval.summary ?? '',
    args: approval.args ?? {},
  }))
  return { ...state, pending, status: run.status }
}
