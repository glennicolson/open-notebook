'use client'

import { useId, useMemo, useState } from 'react'
import { Loader2, Network, RefreshCw, Search, Trash2 } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { Badge } from '@/components/ui/badge'
import {
  isBuildActive,
  type KnowledgeGraphEdge,
  type KnowledgeGraphNode,
  type KnowledgeGraphStatus,
} from '@/lib/api/knowledge-graph'
import {
  useBuildKnowledgeGraph,
  useDeleteKnowledgeGraph,
  useKnowledgeGraph,
  useKnowledgeGraphStatus,
} from '@/lib/hooks/use-knowledge-graph'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { layoutGraph, nodeRadius } from './layout'

const VIEW_WIDTH = 640
const VIEW_HEIGHT = 360
/** Names drawn next to nodes; the rest show on hover/selection. */
const LABELLED_NODES = 25

interface KnowledgeGraphDialogProps {
  notebookId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** A header button that opens the notebook's knowledge graph. */
export function KnowledgeGraphButton({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" size="sm" title={t('chatFeatures.graph.openButton')} onClick={() => setOpen(true)}>
        <Network className="h-4 w-4 sm:mr-2" />
        <span className="sr-only sm:not-sr-only">{t('chatFeatures.graph.openButton')}</span>
      </Button>
      <KnowledgeGraphDialog notebookId={notebookId} open={open} onOpenChange={setOpen} />
    </>
  )
}

export function KnowledgeGraphDialog({ notebookId, open, onOpenChange }: KnowledgeGraphDialogProps) {
  const { t } = useTranslation()
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[760px] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('chatFeatures.graph.title')}</DialogTitle>
          <DialogDescription>{t('chatFeatures.graph.description')}</DialogDescription>
        </DialogHeader>
        {open && <KnowledgeGraphPanel notebookId={notebookId} />}
      </DialogContent>
    </Dialog>
  )
}

export function KnowledgeGraphPanel({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const statusQuery = useKnowledgeGraphStatus(notebookId)
  const graphQuery = useKnowledgeGraph(notebookId)
  const build = useBuildKnowledgeGraph(notebookId)
  const remove = useDeleteKnowledgeGraph(notebookId)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const status = statusQuery.data
  const active = isBuildActive(status?.status)
  const hasGraph = (status?.entities ?? 0) > 0
  const busy = active || build.isPending || remove.isPending
  const nodes = graphQuery.data?.nodes ?? []
  const edges = graphQuery.data?.edges ?? []

  return (
    <div className="space-y-4 text-sm">
      <StatusLine status={status} loading={statusQuery.isLoading} />

      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => build.mutate(false)} disabled={busy}>
          {build.isPending ? (
            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
          ) : (
            <Network className="h-4 w-4 mr-2" />
          )}
          {hasGraph ? t('chatFeatures.graph.update') : t('chatFeatures.graph.build')}
        </Button>
        {hasGraph && (
          <Button size="sm" variant="outline" onClick={() => build.mutate(true)} disabled={busy}>
            <RefreshCw className="h-4 w-4 mr-2" />
            {t('chatFeatures.graph.rebuild')}
          </Button>
        )}
        {(hasGraph || status?.status === 'failed') && (
          <Button
            size="sm"
            variant="outline"
            className="text-destructive hover:text-destructive"
            onClick={() => setConfirmDelete(true)}
            disabled={remove.isPending}
          >
            <Trash2 className="h-4 w-4 mr-2" />
            {t('chatFeatures.graph.delete')}
          </Button>
        )}
      </div>

      <p className="text-xs text-muted-foreground">{t('chatFeatures.graph.costNote')}</p>

      {nodes.length > 0 ? (
        <>
          <GraphCanvas
            nodes={nodes}
            edges={edges}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
          {(graphQuery.data?.total_entities ?? 0) > nodes.length && (
            <p className="text-xs text-muted-foreground">
              {t('chatFeatures.graph.showingTop', {
                shown: nodes.length,
                total: graphQuery.data?.total_entities ?? 0,
              })}
            </p>
          )}
          <EntityList
            nodes={nodes}
            edges={edges}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        </>
      ) : (
        !graphQuery.isLoading && (
          <p className="text-muted-foreground">{t('chatFeatures.graph.empty')}</p>
        )
      )}

      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('chatFeatures.graph.deleteConfirmTitle')}</AlertDialogTitle>
            <AlertDialogDescription>
              {t('chatFeatures.graph.deleteConfirmDescription')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('common.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={() => {
                setSelectedId(null)
                remove.mutate()
              }}
            >
              {t('common.delete')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function StatusLine({ status, loading }: { status?: KnowledgeGraphStatus; loading: boolean }) {
  const { t } = useTranslation()
  if (loading || !status) {
    return <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
  }
  const pending = Math.max(0, status.chunks_total - status.chunks_done)
  return (
    <div className="space-y-2" aria-live="polite">
      {status.status === 'queued' && (
        <p className="text-muted-foreground">{t('chatFeatures.graph.statusQueued')}</p>
      )}
      {status.status === 'running' && (
        <>
          <p className="text-muted-foreground">
            {t('chatFeatures.graph.statusRunning', {
              processed: status.processed,
              total: status.total,
            })}
          </p>
          <Progress value={status.total ? (100 * status.processed) / status.total : 0} />
        </>
      )}
      {status.status === 'none' && (
        <p className="text-muted-foreground">{t('chatFeatures.graph.statusNone')}</p>
      )}
      {status.status === 'failed' && (
        <p className="text-destructive">
          {t('chatFeatures.graph.statusFailed')}
          {status.error ? ` ${status.error}` : ''}
        </p>
      )}
      {status.status === 'cancelled' && (
        <p className="text-muted-foreground">{t('chatFeatures.graph.statusCancelled')}</p>
      )}
      {status.entities > 0 && (
        <p>
          {t('chatFeatures.graph.statusCounts', {
            entities: status.entities,
            relations: status.relations,
          })}
        </p>
      )}
      {!isBuildActive(status.status) && status.failed_chunks > 0 && (
        <p className="text-muted-foreground">
          {t('chatFeatures.graph.failedPassages', { count: status.failed_chunks })}
        </p>
      )}
      {!isBuildActive(status.status) && status.status !== 'none' && pending > 0 && (
        <p className="text-muted-foreground">
          {t('chatFeatures.graph.pendingPassages', { count: pending })}
        </p>
      )}
    </div>
  )
}

interface GraphProps {
  nodes: KnowledgeGraphNode[]
  edges: KnowledgeGraphEdge[]
  selectedId: string | null
  onSelect: (id: string | null) => void
}

function GraphCanvas({ nodes, edges, selectedId, onSelect }: GraphProps) {
  const { t } = useTranslation()
  const positions = useMemo(
    () =>
      layoutGraph(
        nodes.map((n) => ({ id: n.id, weight: n.mention_count })),
        edges,
        { width: VIEW_WIDTH, height: VIEW_HEIGHT }
      ),
    [nodes, edges]
  )
  const maxMentions = useMemo(
    () => nodes.reduce((max, n) => Math.max(max, n.mention_count), 0),
    [nodes]
  )
  const neighbours = useMemo(() => {
    const set = new Set<string>()
    if (!selectedId) return set
    for (const edge of edges) {
      if (edge.source === selectedId) set.add(edge.target)
      if (edge.target === selectedId) set.add(edge.source)
    }
    return set
  }, [edges, selectedId])

  return (
    <svg
      role="img"
      aria-label={t('chatFeatures.graph.graphLabel')}
      viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`}
      className="w-full h-auto rounded-md border bg-card"
      onClick={() => onSelect(null)}
    >
      <g>
        {edges.map((edge) => {
          const a = positions.get(edge.source)
          const b = positions.get(edge.target)
          if (!a || !b) return null
          const lit = selectedId !== null && (edge.source === selectedId || edge.target === selectedId)
          return (
            <line
              key={edge.id}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              className={lit ? 'stroke-teal' : 'stroke-border'}
              strokeWidth={lit ? 1.5 : 1}
            >
              <title>{edge.keywords || edge.description}</title>
            </line>
          )
        })}
      </g>
      <g>
        {nodes.map((node, index) => {
          const point = positions.get(node.id)
          if (!point) return null
          const selected = node.id === selectedId
          const near = neighbours.has(node.id)
          const radius = nodeRadius(node.mention_count, maxMentions)
          const showLabel = selected || near || index < LABELLED_NODES
          return (
            <g
              key={node.id}
              className="cursor-pointer"
              onClick={(event) => {
                event.stopPropagation()
                onSelect(selected ? null : node.id)
              }}
            >
              <circle
                cx={point.x}
                cy={point.y}
                r={radius}
                className={cn(
                  selected ? 'fill-teal stroke-teal-deep' : 'fill-teal-tint stroke-teal',
                  selectedId && !selected && !near && 'opacity-40'
                )}
                strokeWidth={1}
              >
                <title>{`${node.name} (${node.type})`}</title>
              </circle>
              {showLabel && (
                <text
                  x={point.x + radius + 3}
                  y={point.y + 3}
                  className={cn(
                    'fill-foreground text-[10px] pointer-events-none select-none',
                    selectedId && !selected && !near && 'opacity-40'
                  )}
                >
                  {node.name.length > 28 ? `${node.name.slice(0, 27)}…` : node.name}
                </text>
              )}
            </g>
          )
        })}
      </g>
    </svg>
  )
}

function EntityList({ nodes, edges, selectedId, onSelect }: GraphProps) {
  const { t } = useTranslation()
  const searchId = useId()
  const [query, setQuery] = useState('')
  const names = useMemo(() => new Map(nodes.map((n) => [n.id, n.name])), [nodes])
  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    if (!needle) return nodes
    return nodes.filter((n) =>
      `${n.name} ${n.type} ${n.description}`.toLocaleLowerCase().includes(needle)
    )
  }, [nodes, query])
  const selected = nodes.find((n) => n.id === selectedId)
  const connections = selected
    ? edges.filter((e) => e.source === selected.id || e.target === selected.id)
    : []

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="space-y-2">
        <div className="relative">
          <Search className="absolute left-2 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input
            id={searchId}
            aria-label={t('chatFeatures.graph.searchPlaceholder')}
            placeholder={t('chatFeatures.graph.searchPlaceholder')}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            className="pl-8"
          />
        </div>
        <ul aria-label={t('chatFeatures.graph.entityListLabel')} className="max-h-64 overflow-y-auto rounded-md border divide-y">
          {filtered.length === 0 && (
            <li className="p-2 text-muted-foreground">{t('chatFeatures.graph.noMatches')}</li>
          )}
          {filtered.map((node) => (
            <li key={node.id}>
              <button
                type="button"
                onClick={() => onSelect(node.id === selectedId ? null : node.id)}
                aria-pressed={node.id === selectedId}
                className={cn(
                  'w-full text-left px-2 py-1.5 hover:bg-muted flex items-center justify-between gap-2',
                  node.id === selectedId && 'bg-teal-tint'
                )}
              >
                <span className="truncate">{node.name}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{node.mention_count}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="space-y-2">
        {selected ? (
          <>
            <div className="flex items-center gap-2">
              <h3 className="font-semibold break-words">{selected.name}</h3>
              <Badge variant="secondary">{selected.type}</Badge>
            </div>
            <p className="text-xs text-muted-foreground">
              {t('chatFeatures.graph.mentions', { count: selected.mention_count })}
            </p>
            {selected.description && (
              <p className="whitespace-pre-line">{selected.description}</p>
            )}
            {connections.length > 0 && (
              <div className="space-y-1">
                <h4 className="text-xs font-medium text-muted-foreground">
                  {t('chatFeatures.graph.connections')}
                </h4>
                <ul className="space-y-1">
                  {connections.map((edge) => {
                    const otherId = edge.source === selected.id ? edge.target : edge.source
                    return (
                      <li key={edge.id}>
                        <button
                          type="button"
                          className="text-left text-teal hover:underline"
                          onClick={() => onSelect(otherId)}
                        >
                          {names.get(otherId) ?? otherId}
                        </button>
                        {edge.description && (
                          <span className="text-muted-foreground"> — {edge.description}</span>
                        )}
                      </li>
                    )
                  })}
                </ul>
              </div>
            )}
          </>
        ) : (
          <p className="text-muted-foreground">{t('chatFeatures.graph.selectHint')}</p>
        )}
      </div>
    </div>
  )
}
