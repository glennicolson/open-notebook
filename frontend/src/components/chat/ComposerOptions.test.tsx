import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ComposerOptions } from './ComposerOptions'

// useTranslation is mocked globally in setup.ts (t returns the key string)

describe('ComposerOptions documents-only toggle', () => {
  it('is offered only where the chat asks for it', () => {
    render(<ComposerOptions options={{}} onChange={vi.fn()} allowWeb={false} allowImages={false} />)
    expect(screen.queryByText('chatFeatures.notebookSettings.documentsOnlyOn')).toBeNull()
  })

  it('starts from the chat settings and switches per message', () => {
    const onChange = vi.fn()
    render(
      <ComposerOptions
        options={{ response_length: 'short' }}
        onChange={onChange}
        allowWeb={false}
        allowImages={false}
        allowDocumentsOnly
        documentsOnlyDefault
      />
    )
    const toggle = screen.getByRole('button', { name: /documentsOnlyOn/ })
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByText('chatFeatures.composer.webSearch')).toBeNull()

    fireEvent.click(toggle)
    expect(onChange).toHaveBeenCalledWith({ response_length: 'short', documents_only: false })
  })

  it('shows the message choice over the default', () => {
    render(
      <ComposerOptions
        options={{ documents_only: true }}
        onChange={vi.fn()}
        allowDocumentsOnly
        documentsOnlyDefault={false}
      />
    )
    expect(screen.getByRole('button', { name: /documentsOnlyOn/ })).toHaveAttribute('aria-pressed', 'true')
  })
})
