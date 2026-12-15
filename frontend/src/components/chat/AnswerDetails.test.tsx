import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { AnswerDetails, hasAnswerDetails } from './AnswerDetails'
import type { ChatTurnMeta } from '@/lib/types/chat-turn'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const meta: ChatTurnMeta = {
  thinking: 'First I compare the two studies.',
  retrieval: {
    mode: 'hybrid',
    low_relevance: true,
    steps: [
      { kind: 'vector', detail: '12 candidates' },
      { kind: 'fusion', detail: '15 passages fused' },
    ],
  },
  route: { model_id: 'model:fast', model_name: 'small', tier: 'fast', reason: 'short question' },
  passages: [
    {
      ref_id: 'source:a',
      title: 'Quasar survey',
      content: 'quasar jets are bright',
      score: 0.82,
      origin: 'hybrid',
      start: 7,
      end: 29,
    },
    {
      ref_id: 'web:1',
      title: 'Example page',
      content: 'snippet',
      score: null,
      origin: 'web',
      url: 'https://example.org/page',
    },
  ],
}

describe('AnswerDetails', () => {
  it('warns about low relevance and shows the route and mode', () => {
    render(<AnswerDetails meta={meta} onReferenceClick={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent('chatFeatures.retrieval.lowRelevance')
    expect(screen.getByText('chatFeatures.retrieval.modeHybrid')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.retrieval.routeFast')).toBeInTheDocument()
  })

  it('lists passages with their scores and opens a source at the passage', () => {
    const onReferenceClick = vi.fn()
    render(<AnswerDetails meta={meta} onReferenceClick={onReferenceClick} />)
    fireEvent.click(screen.getByText('chatFeatures.retrieval.passagesUsed'))
    expect(screen.getByText('chatFeatures.retrieval.scoreValue')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Quasar survey'))
    expect(onReferenceClick).toHaveBeenCalledWith('source', 'source:a', {
      sourceId: 'source:a',
      start: 7,
      end: 29,
    })
  })

  it('opens the thinking trace while the answer is written', () => {
    render(<AnswerDetails meta={meta} onReferenceClick={vi.fn()} streaming />)
    expect(screen.getByText('First I compare the two studies.')).toBeInTheDocument()
  })

  it('shows retrieval steps on demand', () => {
    render(<AnswerDetails meta={meta} onReferenceClick={vi.fn()} />)
    fireEvent.click(screen.getByText('chatFeatures.retrieval.steps'))
    expect(screen.getByText('chatFeatures.retrieval.stepVector')).toBeInTheDocument()
  })

  it('knows when there is nothing to show', () => {
    expect(hasAnswerDetails(undefined)).toBe(false)
    expect(hasAnswerDetails({})).toBe(false)
    expect(hasAnswerDetails({ thinking: 'x' })).toBe(true)
  })
})
