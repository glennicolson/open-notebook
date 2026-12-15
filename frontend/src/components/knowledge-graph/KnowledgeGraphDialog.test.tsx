import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { KnowledgeGraphButton, KnowledgeGraphPanel } from './KnowledgeGraphDialog'
import type { KnowledgeGraphStatus, KnowledgeGraphView } from '@/lib/api/knowledge-graph'

const buildMutate = vi.fn()
const removeMutate = vi.fn()
let status: Partial<KnowledgeGraphStatus> | undefined
let view: KnowledgeGraphView | undefined

vi.mock('@/lib/hooks/use-knowledge-graph', () => ({
  useKnowledgeGraphStatus: () => ({ data: status, isLoading: false }),
  useKnowledgeGraph: () => ({ data: view, isLoading: false }),
  useBuildKnowledgeGraph: () => ({ mutate: buildMutate, isPending: false }),
  useDeleteKnowledgeGraph: () => ({ mutate: removeMutate, isPending: false }),
}))

const baseStatus: KnowledgeGraphStatus = {
  notebook_id: 'notebook:n1',
  status: 'completed',
  processed: 3,
  total: 3,
  remaining: 0,
  failed_chunks: 0,
  entities: 3,
  relations: 2,
  chunks_total: 4,
  chunks_done: 3,
}

const graph: KnowledgeGraphView = {
  nodes: [
    { id: 'kg_entity:1', name: 'Charles Babbage', type: 'person', description: 'An inventor.', mention_count: 2 },
    { id: 'kg_entity:2', name: 'Analytical Engine', type: 'technology', description: 'A machine.', mention_count: 2 },
    { id: 'kg_entity:3', name: 'Ada Lovelace', type: 'person', description: 'Wrote notes.', mention_count: 1 },
  ],
  edges: [
    { id: 'kg_relation:1', source: 'kg_entity:1', target: 'kg_entity:2', description: 'Designed it.', keywords: 'design', weight: 6 },
    { id: 'kg_relation:2', source: 'kg_entity:3', target: 'kg_entity:2', description: 'Wrote notes on it.', keywords: 'notes', weight: 8 },
  ],
  total_entities: 3,
  total_relations: 2,
}

describe('KnowledgeGraphPanel', () => {
  beforeEach(() => {
    buildMutate.mockReset()
    removeMutate.mockReset()
    status = { ...baseStatus }
    view = graph
  })

  it('draws the graph, filters the entity list and shows a selection', () => {
    render(<KnowledgeGraphPanel notebookId="notebook:n1" />)
    const svg = screen.getByRole('img', { name: 'chatFeatures.graph.graphLabel' })
    expect(svg.querySelectorAll('circle')).toHaveLength(3)
    expect(svg.querySelectorAll('line')).toHaveLength(2)
    expect(screen.getByText('chatFeatures.graph.statusCounts')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.graph.pendingPassages')).toBeInTheDocument()

    const list = screen.getByRole('list', { name: 'chatFeatures.graph.entityListLabel' })
    fireEvent.change(screen.getByPlaceholderText('chatFeatures.graph.searchPlaceholder'), {
      target: { value: 'ada' },
    })
    expect(within(list).getAllByRole('button')).toHaveLength(1)

    fireEvent.click(within(list).getByRole('button', { name: /Ada Lovelace/ }))
    expect(screen.getByText('Wrote notes.')).toBeInTheDocument()
    // The connection leads to the other entity.
    fireEvent.click(screen.getByRole('button', { name: 'Analytical Engine' }))
    expect(screen.getByText('A machine.')).toBeInTheDocument()
  })

  it('updates, rebuilds and deletes after confirmation', () => {
    render(<KnowledgeGraphPanel notebookId="notebook:n1" />)
    fireEvent.click(screen.getByRole('button', { name: /chatFeatures.graph.update/ }))
    expect(buildMutate).toHaveBeenCalledWith(false)
    fireEvent.click(screen.getByRole('button', { name: /chatFeatures.graph.rebuild/ }))
    expect(buildMutate).toHaveBeenLastCalledWith(true)

    fireEvent.click(screen.getByRole('button', { name: /chatFeatures.graph.delete/ }))
    fireEvent.click(screen.getByRole('button', { name: 'common.delete' }))
    expect(removeMutate).toHaveBeenCalled()
  })

  it('shows progress and disables building while a build runs', () => {
    status = { ...baseStatus, status: 'running', processed: 1, total: 4, entities: 0 }
    view = { nodes: [], edges: [], total_entities: 0, total_relations: 0 }
    render(<KnowledgeGraphPanel notebookId="notebook:n1" />)
    expect(screen.getByText('chatFeatures.graph.statusRunning')).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /chatFeatures.graph.build/ })).toBeDisabled()
    expect(screen.getByText('chatFeatures.graph.empty')).toBeInTheDocument()
  })

  it('shows a failed build with its reason', () => {
    status = { ...baseStatus, status: 'failed', error: 'no model', entities: 0 }
    view = { nodes: [], edges: [], total_entities: 0, total_relations: 0 }
    render(<KnowledgeGraphPanel notebookId="notebook:n1" />)
    expect(screen.getByText(/chatFeatures.graph.statusFailed no model/)).toBeInTheDocument()
  })
})

describe('KnowledgeGraphButton', () => {
  it('opens the dialog', () => {
    status = { ...baseStatus }
    view = graph
    render(<KnowledgeGraphButton notebookId="notebook:n1" />)
    fireEvent.click(screen.getByRole('button', { name: /chatFeatures.graph.openButton/ }))
    expect(screen.getByText('chatFeatures.graph.title')).toBeInTheDocument()
  })
})
