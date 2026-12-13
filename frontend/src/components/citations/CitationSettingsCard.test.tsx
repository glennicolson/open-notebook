import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { CitationSettings } from '@/lib/types/citations'
import { CitationSettingsCard } from './CitationSettingsCard'

const update = vi.fn()
let settings: CitationSettings | undefined

vi.mock('@/lib/hooks/use-citation-verification', () => ({
  useCitationSettings: () => ({ data: settings }),
  useUpdateCitationSettings: () => ({ mutate: update, isPending: false }),
}))
vi.mock('@/components/common/ModelSelector', () => ({
  ModelSelector: ({ onChange }: { onChange: (value: string) => void }) => (
    <button onClick={() => onChange('model:judge')}>pick-model</button>
  ),
}))

describe('CitationSettingsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    settings = { enabled: true, use_embeddings: true, flag_uncited: true, llm_entailment: false, entailment_model: null }
  })

  it('saves each switch as it changes and keeps the model check off by default', () => {
    render(<CitationSettingsCard />)
    const boxes = screen.getAllByRole('checkbox')
    expect(boxes.map(box => box.getAttribute('aria-checked'))).toEqual(['true', 'true', 'true', 'false'])
    expect(screen.queryByText('pick-model')).toBeNull()

    fireEvent.click(boxes[3])
    expect(update).toHaveBeenLastCalledWith({ llm_entailment: true })
    fireEvent.click(boxes[2])
    expect(update).toHaveBeenLastCalledWith({ flag_uncited: false })
  })

  it('offers a model only when the model check is on, and locks the rest when verification is off', () => {
    settings = { enabled: true, use_embeddings: true, flag_uncited: true, llm_entailment: true, entailment_model: null }
    const { rerender } = render(<CitationSettingsCard />)
    fireEvent.click(screen.getByText('pick-model'))
    expect(update).toHaveBeenLastCalledWith({ entailment_model: 'model:judge' })

    settings = { ...settings, enabled: false }
    rerender(<CitationSettingsCard />)
    const boxes = screen.getAllByRole('checkbox')
    expect(boxes[0]).not.toBeDisabled()
    expect(boxes.slice(1).every(box => (box as HTMLButtonElement).disabled)).toBe(true)
    expect(screen.queryByText('pick-model')).toBeNull()
  })

  it('renders nothing until the settings load', () => {
    settings = undefined
    const { container } = render(<CitationSettingsCard />)
    expect(container).toBeEmptyDOMElement()
  })
})
