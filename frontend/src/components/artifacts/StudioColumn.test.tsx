import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import type { Artifact, ArtifactType } from '@/lib/types/artifacts'
import { StudioColumn } from './StudioColumn'

const generate = vi.fn()
let artifacts: Partial<Artifact>[] | undefined

const types: Partial<ArtifactType>[] = [
  { id: 'artifact_type:mind', name: 'mind_map', title: 'Mind map', description: 'A map of the ideas' },
  { id: 'artifact_type:cards', name: 'flashcards', title: 'Flashcards', description: 'Cards to study' },
]

vi.mock('@/lib/hooks/use-artifacts', () => ({
  useArtifactTypes: () => ({ data: types }),
  useArtifacts: () => ({ data: artifacts, isLoading: false }),
  useGenerateArtifact: () => ({ mutate: generate, isPending: false }),
  useGenerateFromUpload: () => ({ mutate: vi.fn(), isPending: false }),
  useOutputCapabilities: () => ({ data: undefined }),
  useOutputSettings: () => ({ data: undefined }),
}))
vi.mock('./ArtifactViewerDialog', () => ({
  ArtifactViewerDialog: ({ artifactId }: { artifactId: string | null }) => <div data-testid="viewer">{artifactId}</div>,
}))

const sources = [
  { id: 'source:a', title: 'Tide tables' },
  { id: 'source:b', title: null },
]

const openGenerateDialog = (typeTitle: string) => {
  fireEvent.keyDown(screen.getByRole('button', { name: /artifacts.generate/ }), { key: 'ArrowDown' })
  fireEvent.click(screen.getByRole('menuitem', { name: new RegExp(typeTitle) }))
  return screen.getByRole('dialog')
}

describe('StudioColumn', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    artifacts = []
  })

  it('shows an empty state, then the artifacts with their status', () => {
    const { rerender } = render(<StudioColumn notebookId="notebook:n" sources={sources} />)
    expect(screen.getByText('artifacts.emptyTitle')).toBeInTheDocument()

    artifacts = [
      { id: 'generated_artifact:1', title: 'Tides mind map', type_title: 'Mind map', status: 'completed', created: '2026-01-01 10:00:00' },
      { id: 'generated_artifact:2', title: 'Tides deck', type_title: 'Slide deck', status: 'running', created: '2026-01-01 10:05:00' },
      { id: 'generated_artifact:3', title: 'Tides quiz', type_title: 'Quiz', status: 'failed', created: '2026-01-01 10:06:00' },
    ]
    rerender(<StudioColumn notebookId="notebook:n" sources={sources} />)
    const rows = screen.getAllByRole('listitem')
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).queryByText('artifacts.statusCompleted')).toBeNull()
    expect(within(rows[1]).getByText('artifacts.statusRunning')).toBeInTheDocument()
    expect(within(rows[2]).getByText('artifacts.statusFailed')).toBeInTheDocument()

    fireEvent.click(within(rows[0]).getByRole('button'))
    expect(screen.getByTestId('viewer')).toHaveTextContent('generated_artifact:1')
  })

  it('shows the step and count of a running output', () => {
    artifacts = [
      {
        id: 'generated_artifact:4', title: 'Tides comic', type_title: 'Comic', status: 'running',
        created: '2026-01-01 10:00:00', progress: { step: 'panels', done: 2, total: 6 },
      },
    ]
    render(<StudioColumn notebookId="notebook:n" sources={sources} />)
    expect(screen.getByTestId('artifact-progress')).toHaveTextContent('outputs.progress.steps.panels · outputs.progress.count')
  })

  it('lists every type in the Generate menu, with a link to manage them', () => {
    render(<StudioColumn notebookId="notebook:n" sources={sources} />)
    fireEvent.keyDown(screen.getByRole('button', { name: /artifacts.generate/ }), { key: 'ArrowDown' })
    const items = screen.getAllByRole('menuitem')
    expect(items.map(item => item.textContent)).toEqual([
      'Mind mapA map of the ideas',
      'FlashcardsCards to study',
      'artifacts.manageTypes',
    ])
    expect(items[2]).toHaveAttribute('href', '/artifact-types')
  })

  it('queues an artifact from the chosen sources and instructions', () => {
    render(<StudioColumn notebookId="notebook:n" sources={sources} />)
    const dialog = openGenerateDialog('Flashcards')
    const boxes = within(dialog).getAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    expect(within(dialog).getByText('artifacts.untitledSource')).toBeInTheDocument()

    fireEvent.click(boxes[1])
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: '  Only chapter two  ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'artifacts.generate' }))

    expect(generate.mock.calls[0][0]).toEqual({
      notebook_id: 'notebook:n',
      type_id: 'artifact_type:cards',
      source_ids: ['source:a'],
      instructions: 'Only chapter two',
    })
  })

  it('will not generate from nothing', () => {
    render(<StudioColumn notebookId="notebook:n" sources={[]} />)
    const dialog = openGenerateDialog('Mind map')
    expect(within(dialog).getByText('artifacts.noSources')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'artifacts.generate' })).toBeDisabled()
  })
})
