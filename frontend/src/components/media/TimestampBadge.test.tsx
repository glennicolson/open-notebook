import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { TimestampBadge } from './TimestampBadge'

describe('TimestampBadge', () => {
  it('shows the formatted time and calls onOpen with the source and second', () => {
    const onOpen = vi.fn()
    render(<TimestampBadge sourceId="source:talk" seconds={754.2} onOpen={onOpen} />)
    const button = screen.getByRole('button', { name: 'chatFeatures.media.playFrom' })
    expect(button).toHaveTextContent('12:34')
    fireEvent.click(button)
    expect(onOpen).toHaveBeenCalledWith('source:talk', 754.2)
  })

  it('is a plain label without onOpen', () => {
    render(<TimestampBadge sourceId="source:talk" seconds={5} />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText('0:05')).toBeInTheDocument()
  })

  it('names the speaker when the transcript has one', () => {
    render(<TimestampBadge sourceId="source:talk" seconds={754.2} speaker="Speaker 2" />)
    expect(screen.getByText('12:34 · Speaker 2')).toBeInTheDocument()
  })
})
