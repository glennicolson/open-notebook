import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { DiscoverSourcesDialog } from './DiscoverSourcesDialog'
import type { DiscoveryRun } from '@/lib/types/living'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  run: undefined as unknown,
  start: vi.fn(),
  add: vi.fn(),
}))

vi.mock('@/lib/hooks/use-living', () => ({
  useDiscoveryProviders: () => ({
    data: [
      { name: 'arxiv', label: 'arXiv', description: 'Preprints', requires_config: false, configured: true, enabled: true },
      { name: 'crossref', label: 'Crossref', description: 'DOIs', requires_config: false, configured: true, enabled: false },
      { name: 'searxng', label: 'SearXNG', description: 'Web', requires_config: true, configured: false, enabled: true },
    ],
  }),
  useDiscoveryRuns: () => ({ data: [] }),
  useDiscoveryRun: (runId: string | null) => ({ data: runId ? state.run : undefined }),
  useStartDiscovery: () => ({ mutate: state.start, isPending: false }),
  useAddDiscoveryCandidates: () => ({ mutate: state.add, isPending: false }),
}))

function makeRun(overrides: Partial<DiscoveryRun> = {}): DiscoveryRun {
  return {
    id: 'discovery_run:r1',
    notebook_id: 'notebook:n1',
    question: 'remote work',
    providers: ['arxiv'],
    suggest_queries: false,
    status: 'completed',
    progress: {},
    queries: ['remote work'],
    warnings: [],
    candidate_count: 2,
    candidates: [
      { title: 'Paper A', url: 'https://a.example/1', snippet: 'About A', provider: 'arxiv', score: 2 },
      {
        title: 'Paper B',
        url: 'https://b.example/2',
        snippet: 'About B',
        provider: 'arxiv',
        score: 1,
        added_source_id: 'source:s9',
      },
    ],
    ...overrides,
  }
}

function searchFor(question: string) {
  state.start.mockImplementation((_payload, options) => options.onSuccess({ id: 'discovery_run:r1' }))
  fireEvent.change(screen.getByLabelText('discovery.questionLabel'), { target: { value: question } })
  fireEvent.click(screen.getByRole('button', { name: 'discovery.search' }))
}

const renderDialog = () =>
  render(<DiscoverSourcesDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)

describe('DiscoverSourcesDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.run = undefined
  })

  it('cannot search without a question', () => {
    renderDialog()
    expect(screen.getByRole('button', { name: 'discovery.search' })).toBeDisabled()
  })

  it('searches the enabled, ready providers by default', () => {
    renderDialog()
    expect(screen.getByLabelText('arXiv')).toBeChecked()
    expect(screen.getByLabelText('Crossref')).not.toBeChecked()
    // Enabled in Settings, but it has no address yet.
    expect(screen.getByLabelText('SearXNG')).toBeDisabled()
    expect(screen.getByLabelText('SearXNG')).not.toBeChecked()

    fireEvent.click(screen.getByLabelText('Crossref'))
    searchFor('  remote work ')

    expect(state.start).toHaveBeenCalledWith(
      { question: 'remote work', providers: ['arxiv', 'crossref'], suggest_queries: false },
      expect.anything()
    )
  })

  it('shows progress while the search runs', () => {
    state.run = makeRun({ status: 'running', progress: { stage: 'ranking' }, candidates: null })
    renderDialog()
    searchFor('remote work')
    expect(screen.getByText('discovery.progressRanking')).toBeInTheDocument()
    expect(screen.queryByTestId('discovery-candidate')).not.toBeInTheDocument()
  })

  it('adds only the candidates the user ticked', () => {
    state.run = makeRun()
    renderDialog()
    searchFor('remote work')

    expect(screen.getAllByTestId('discovery-candidate')).toHaveLength(2)
    // Nothing is selected to begin with, so nothing can be added yet.
    expect(screen.getByRole('button', { name: 'discovery.addSelected' })).toBeDisabled()
    expect(state.add).not.toHaveBeenCalled()

    // A candidate that is already a source cannot be added twice.
    expect(screen.getByLabelText('Paper B')).toBeDisabled()
    expect(screen.getByText('discovery.added')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Paper A'))
    fireEvent.click(screen.getByLabelText('discovery.writeReport'))
    fireEvent.click(screen.getByRole('button', { name: 'discovery.addSelected' }))

    expect(state.add).toHaveBeenCalledWith(
      { runId: 'discovery_run:r1', urls: ['https://a.example/1'], writeReport: true },
      expect.anything()
    )
  })

  it('surfaces provider warnings and a failed search', () => {
    state.run = makeRun({
      status: 'failed',
      error: 'No search service answered.',
      warnings: ['Semantic Scholar: rate limited'],
      candidates: null,
    })
    renderDialog()
    searchFor('remote work')

    expect(screen.getByText('No search service answered.')).toBeInTheDocument()
    expect(screen.getByText('Semantic Scholar: rate limited')).toBeInTheDocument()
  })
})
