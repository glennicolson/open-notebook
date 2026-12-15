import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { RepoLink } from './RepoLink'

describe('RepoLink', () => {
  it('links to the repository when its address is known', () => {
    render(<RepoLink path="docs/guide.md#part" baseUrl="https://git.example.com/blob/main">Guide</RepoLink>)
    expect(screen.getByRole('link', { name: 'Guide' })).toHaveAttribute(
      'href',
      'https://git.example.com/blob/main/docs/guide.md#part'
    )
  })

  it('names the file when it is not, and for an address that is not a web page', () => {
    for (const baseUrl of ['', 'javascript:alert(1)']) {
      const { unmount } = render(<RepoLink path="docs/guide.md#part" baseUrl={baseUrl}>Guide</RepoLink>)
      expect(screen.queryByRole('link')).toBeNull()
      expect(screen.getByText('docs/guide.md')).toBeInTheDocument()
      unmount()
    }
  })
})
