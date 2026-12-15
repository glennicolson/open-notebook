import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { PasteContentDialog } from './PasteContentDialog'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({ paste: vi.fn() }))

vi.mock('@/lib/hooks/use-sources-batch', () => ({
  usePasteContent: () => ({ mutate: state.paste, isPending: false }),
}))

const clipboard = (data: Record<string, string>) => ({
  clipboardData: { getData: (type: string) => data[type] ?? '' },
})

describe('PasteContentDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  const renderDialog = () => render(<PasteContentDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)

  it('sends the clipboard HTML and title', () => {
    renderDialog()
    const area = screen.getByLabelText('sourcesBatch.pasteArea')
    fireEvent.paste(area, clipboard({ 'text/html': '<h2>Plan</h2><ul><li>One</li></ul>', 'text/plain': 'Plan\nOne' }))
    expect(area).toHaveValue('Plan\nOne')
    expect(screen.getByText('sourcesBatch.pasteRichKept')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('sourcesBatch.pasteTitleLabel'), { target: { value: 'Q3 plan' } })
    fireEvent.click(screen.getByRole('button', { name: 'sourcesBatch.pasteAdd' }))
    expect(state.paste).toHaveBeenCalledWith(
      { html: '<h2>Plan</h2><ul><li>One</li></ul>', title: 'Q3 plan' },
      expect.anything()
    )
  })

  it('sends typed or plain text as Markdown', () => {
    renderDialog()
    const add = screen.getByRole('button', { name: 'sourcesBatch.pasteAdd' })
    expect(add).toBeDisabled()
    fireEvent.change(screen.getByLabelText('sourcesBatch.pasteArea'), { target: { value: '# Notes' } })
    fireEvent.click(add)
    expect(state.paste).toHaveBeenCalledWith({ markdown: '# Notes', title: null }, expect.anything())
  })
})
