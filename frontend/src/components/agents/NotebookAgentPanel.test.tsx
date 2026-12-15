import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { NotebookAgentPanel } from './NotebookAgentPanel'
import { EMPTY_CHAT, type ChatState } from '@/lib/agents/stream'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const runs = vi.fn()
const createRun = vi.fn()
const chatState = vi.fn()

vi.mock('@/lib/hooks/use-agents', () => ({
  useAgentRuns: (notebookId: string) => runs(notebookId),
  useCreateAgentRun: () => ({ mutate: createRun, isPending: false }),
}))

vi.mock('@/lib/hooks/use-agent-chat', () => ({
  useAgentChat: (runId: string) => ({
    state: chatState(runId),
    isLoading: false,
    streaming: false,
    send: vi.fn(),
    stop: vi.fn(),
  }),
}))

const PNG = 'iVBORw0KGgo='

describe('NotebookAgentPanel', () => {
  beforeEach(() => {
    // jsdom has no layout: AgentChat scrolls its last item into view.
    Element.prototype.scrollIntoView = vi.fn()
    runs.mockReset()
    createRun.mockReset()
    chatState.mockReset().mockReturnValue(EMPTY_CHAT)
  })

  it('opens the notebook’s latest agent conversation, with a chart from the sandbox', () => {
    runs.mockReturnValue({ data: [{ id: 'agent_run:new', title: 'Sales' }, { id: 'agent_run:old', title: '' }], isLoading: false })
    const state: ChatState = {
      ...EMPTY_CHAT,
      items: [
        { kind: 'user', text: 'Chart the totals' },
        { kind: 'attachment', attachment: { kind: 'chart', name: 'totals.png', title: 'Totals by month', png_base64: PNG } },
        { kind: 'assistant', text: 'Here is the chart.' },
      ],
    }
    chatState.mockReturnValue(state)

    render(<NotebookAgentPanel notebookId="notebook:nb" onExit={vi.fn()} />)

    expect(runs).toHaveBeenCalledWith('notebook:nb')
    expect(chatState).toHaveBeenCalledWith('agent_run:new')
    expect(screen.getByText('Totals by month')).toBeInTheDocument()
    const chart = screen.getByRole('img', { name: 'agents.chartAlt' })
    expect(chart.getAttribute('src')).toBe(`data:image/png;base64,${PNG}`)
    expect(screen.getByText('Here is the chart.')).toBeInTheDocument()
  })

  it('starts a conversation for the notebook with the general agent', () => {
    runs.mockReturnValue({ data: [], isLoading: false })
    render(<NotebookAgentPanel notebookId="notebook:nb" onExit={vi.fn()} />)

    expect(screen.getByText('chatFeatures.composer.agentModeHint')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /agents.newConversation/ }))
    expect(createRun).toHaveBeenCalledWith(
      { notebook_id: 'notebook:nb', agent_id: null, model_id: null, title: '' },
      expect.anything()
    )
  })

  it('goes back to the regular chat', () => {
    runs.mockReturnValue({ data: [], isLoading: false })
    const onExit = vi.fn()
    render(<NotebookAgentPanel notebookId="notebook:nb" onExit={onExit} />)
    fireEvent.click(screen.getByRole('button', { name: /chatFeatures.composer.backToChat/ }))
    expect(onExit).toHaveBeenCalled()
  })
})
