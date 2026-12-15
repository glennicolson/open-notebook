import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { Artifact } from '@/lib/types/artifacts'
import { ARTIFACT_RENDERERS, ArtifactView } from './registry'

const openModal = vi.fn()
vi.mock('@/lib/hooks/use-modal-manager', () => ({ useModalManager: () => ({ openModal }) }))
vi.mock('@/components/ui/markdown-renderer', () => ({
  MarkdownRenderer: ({ children }: { children: string }) => <pre data-testid="markdown">{children}</pre>,
}))
vi.mock('./QuizRenderer', () => ({ QuizRenderer: () => <div data-testid="quiz" /> }))

const artifact = (overrides: Partial<Artifact>): Artifact => ({
  id: 'generated_artifact:a', notebook_id: 'notebook:n', type_name: 'x', type_title: 'X', title: 'An artifact',
  status: 'completed', output_format: 'json', renderer: 'json', source_ids: [], export_formats: [],
  created: '2026-01-01 00:00:00', updated: '2026-01-01 00:00:00', ...overrides,
})

describe('artifact renderer registry', () => {
  it('has a renderer for every id the API offers', () => {
    expect(Object.keys(ARTIFACT_RENDERERS).sort()).toEqual(
      [
        'analysis', 'comic', 'diagram', 'file_edit', 'flashcards', 'infographic', 'json', 'markdown', 'mermaid',
        'quiz', 'site', 'slides', 'table', 'timeline', 'video',
      ]
    )
  })

  it('draws markdown as is and mermaid as a fenced diagram', () => {
    const { rerender } = render(
      <ArtifactView artifact={artifact({ output_format: 'markdown', renderer: 'markdown', content: '# Guide' })} />
    )
    expect(screen.getByTestId('markdown')).toHaveTextContent('# Guide')
    rerender(<ArtifactView artifact={artifact({ output_format: 'mermaid', renderer: 'mermaid', content: 'mindmap\n  root((Tides))' })} />)
    expect(screen.getByTestId('markdown').textContent).toBe('```mermaid\nmindmap\n  root((Tides))\n```')
  })

  it('falls back by output format, then to raw JSON, for an unknown renderer', () => {
    const { rerender } = render(
      <ArtifactView artifact={artifact({ output_format: 'markdown', renderer: 'hologram', content: 'plain' })} />
    )
    expect(screen.getByTestId('markdown')).toHaveTextContent('plain')
    rerender(<ArtifactView artifact={artifact({ renderer: 'hologram', data: { a: 1 } })} />)
    expect(screen.getByTestId('markdown').textContent).toContain('"a": 1')
  })

  it('draws a timeline whose events link to their passage', () => {
    render(
      <ArtifactView
        artifact={artifact({
          renderer: 'timeline',
          data: {
            events: [
              { date: '1874', title: 'Lamp first lit', description: 'Oil lamp.', source_id: 'source:light', quote: 'first lit in 1874', char_start: 10, char_end: 27 },
              { date: '1902', title: 'Electric lamp' },
            ],
          },
        })}
      />
    )
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByText('Lamp first lit')).toBeInTheDocument()
    const links = screen.getAllByRole('button', { name: 'artifacts.sourcePassage' })
    expect(links).toHaveLength(1)
    fireEvent.click(links[0])
    expect(openModal).toHaveBeenCalledWith('source', 'source:light', { start: 10, end: 27 })
  })

  it('draws a table with header cells, tolerating malformed rows', () => {
    render(
      <ArtifactView
        artifact={artifact({ renderer: 'table', data: { columns: ['Item', 'Cost'], rows: [['Lamp', 12], 'oops', ['Lens', null]] } })}
      />
    )
    expect(screen.getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['Item', 'Cost'])
    expect(screen.getAllByRole('rowheader').map(cell => cell.textContent)).toEqual(['Lamp', 'Lens'])
    expect(screen.getByRole('cell', { name: '12' })).toBeInTheDocument()
  })

  it('moves through slides with buttons and keys', () => {
    render(
      <ArtifactView
        artifact={artifact({
          renderer: 'slides',
          data: { title: 'Tides', subtitle: 'A short deck', slides: [{ title: 'Causes', bullets: ['Moon', 'Sun'], notes: 'Say more' }, { title: 'Effects', bullets: [] }] },
        })}
      />
    )
    const deck = screen.getByRole('group', { name: 'artifacts.slidesLabel' })
    const position = () => screen.getByTestId('slide-position').textContent
    expect(position()).toBe('1 / 3')
    expect(screen.getByRole('heading', { name: 'Tides' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'artifacts.previousSlide' })).toBeDisabled()

    fireEvent.keyDown(deck, { key: 'ArrowRight' })
    expect(position()).toBe('2 / 3')
    expect(screen.getByText('Moon')).toBeInTheDocument()
    expect(screen.getByText('Say more')).toBeInTheDocument()

    fireEvent.keyDown(deck, { key: 'End' })
    expect(position()).toBe('3 / 3')
    fireEvent.keyDown(deck, { key: 'ArrowRight' })
    expect(position()).toBe('3 / 3')
    fireEvent.keyDown(deck, { key: 'Home' })
    expect(position()).toBe('1 / 3')
    fireEvent.click(screen.getByRole('button', { name: 'artifacts.nextSlide' }))
    expect(position()).toBe('2 / 3')
  })

  it('lists flashcards with a link to the study page', () => {
    render(
      <ArtifactView
        artifact={artifact({ renderer: 'flashcards', data: { cards: [{ front: 'Q1', back: 'A1' }, { front: 'Q2', back: 'A2', source_id: 'source:s' }] } })}
      />
    )
    expect(screen.getByText('Q1')).toBeInTheDocument()
    expect(screen.getByText('A2')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /study.studyNow/ })).toHaveAttribute('href', '/study?notebook=notebook%3An')
  })
})
