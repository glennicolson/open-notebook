import apiClient from './client'

// Hand-written until the OpenAPI types are regenerated; they mirror
// api/routers/knowledge_graph.py.

export type KnowledgeGraphBuildState =
  | 'none'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface KnowledgeGraphStatus {
  notebook_id: string
  status: KnowledgeGraphBuildState | string
  processed: number
  total: number
  remaining: number
  failed_chunks: number
  entities: number
  relations: number
  chunks_total: number
  chunks_done: number
  error?: string | null
  command_id?: string | null
  created_by?: string | null
  started?: string | null
  finished?: string | null
  updated?: string | null
}

export interface KnowledgeGraphNode {
  id: string
  name: string
  type: string
  description: string
  mention_count: number
}

export interface KnowledgeGraphEdge {
  id: string
  source: string
  target: string
  description: string
  keywords: string
  weight: number
}

export interface KnowledgeGraphView {
  nodes: KnowledgeGraphNode[]
  edges: KnowledgeGraphEdge[]
  total_entities: number
  total_relations: number
}

const base = (notebookId: string) =>
  `/notebooks/${encodeURIComponent(notebookId)}/knowledge-graph`

export const knowledgeGraphApi = {
  status: async (notebookId: string) => {
    const response = await apiClient.get<KnowledgeGraphStatus>(`${base(notebookId)}/status`)
    return response.data
  },

  view: async (notebookId: string, limit = 200) => {
    const response = await apiClient.get<KnowledgeGraphView>(base(notebookId), {
      params: { limit },
    })
    return response.data
  },

  /** Queues a build; passages already read are skipped unless `rebuild`. */
  build: async (notebookId: string, rebuild = false) => {
    const response = await apiClient.post<KnowledgeGraphStatus>(`${base(notebookId)}/build`, {
      rebuild,
    })
    return response.data
  },

  remove: async (notebookId: string) => {
    const response = await apiClient.delete<{ deleted: boolean }>(base(notebookId))
    return response.data
  },
}

/** Whether a build is waiting or working (the UI polls while it is). */
export function isBuildActive(status?: string | null): boolean {
  return status === 'queued' || status === 'running'
}
