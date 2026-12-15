'use client'

import { useState } from 'react'
import { AlertTriangle, Brain, ChevronRight, ExternalLink, Gauge, ListChecks, Route } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { TimestampBadge } from '@/components/media/TimestampBadge'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import type { ChatPassage, ChatTurnMeta } from '@/lib/types/chat-turn'
import type { PassageHighlight } from '@/lib/types/citations'

interface AnswerDetailsProps {
  meta: ChatTurnMeta
  /** Opens a source or note, at the passage when offsets are known. */
  onReferenceClick: (type: string, id: string, highlight?: PassageHighlight) => void
  /** Still being written: the reasoning section opens on its own. */
  streaming?: boolean
}

// Retrieval step kinds the server reports, with their labels. The literals
// matter: the locale parity test scans for used keys.
const STEP_LABELS: Record<string, string> = {
  auto: 'chatFeatures.retrieval.stepAuto',
  full: 'chatFeatures.retrieval.stepFull',
  scope: 'chatFeatures.retrieval.stepScope',
  vector: 'chatFeatures.retrieval.stepVector',
  text: 'chatFeatures.retrieval.stepText',
  graph: 'chatFeatures.retrieval.stepGraph',
  fusion: 'chatFeatures.retrieval.stepFusion',
  rerank: 'chatFeatures.retrieval.stepRerank',
  threshold: 'chatFeatures.retrieval.stepThreshold',
  select: 'chatFeatures.retrieval.stepSelect',
  library: 'chatFeatures.retrieval.stepLibrary',
}

const MODE_LABELS: Record<string, string> = {
  full: 'chatFeatures.retrieval.modeFull',
  hybrid: 'chatFeatures.retrieval.modeHybrid',
  graph: 'chatFeatures.retrieval.modeGraph',
  library: 'chatFeatures.retrieval.modeLibrary',
}

const ORIGIN_LABELS: Record<string, string> = {
  vector: 'chatFeatures.retrieval.originVector',
  text: 'chatFeatures.retrieval.originText',
  hybrid: 'chatFeatures.retrieval.originHybrid',
  graph: 'chatFeatures.retrieval.originGraph',
  web: 'chatFeatures.retrieval.originWeb',
  full: 'chatFeatures.retrieval.originFull',
}

const NOTICE_LABELS: Record<string, string> = {
  web_local_only: 'chatFeatures.retrieval.noticeWebLocalOnly',
  web_failed: 'chatFeatures.retrieval.noticeWebFailed',
}

function referenceType(refId: string): string {
  return refId.split(':', 1)[0]
}

/** A relevance score as a small bar and percentage. */
export function RelevanceScore({ score }: { score: number }) {
  const { t } = useTranslation()
  const percent = Math.round(Math.max(0, Math.min(1, score)) * 100)
  return (
    <span
      className="inline-flex items-center gap-1.5"
      title={t('chatFeatures.retrieval.scoreTitle', { score: percent })}
    >
      <span className="h-1.5 w-12 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className="block h-full rounded-full bg-teal" style={{ width: `${percent}%` }} />
      </span>
      <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
        {t('chatFeatures.retrieval.scoreValue', { score: percent })}
      </span>
    </span>
  )
}

function PassageRow({
  passage,
  onReferenceClick,
}: {
  passage: ChatPassage
  onReferenceClick: AnswerDetailsProps['onReferenceClick']
}) {
  const { t } = useTranslation()
  const type = referenceType(passage.ref_id)
  const highlight =
    passage.start != null && passage.end != null && passage.end > passage.start
      ? { sourceId: passage.ref_id, start: passage.start, end: passage.end }
      : undefined
  const open = () => {
    if (passage.origin === 'web' && passage.url) {
      window.open(passage.url, '_blank', 'noopener,noreferrer')
      return
    }
    onReferenceClick(type, passage.ref_id, type === 'source' ? highlight : undefined)
  }
  const originKey = ORIGIN_LABELS[passage.origin]
  return (
    <li className="rounded-md border bg-card px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={open}
          className="min-w-0 flex-1 truncate text-left text-xs font-medium text-foreground hover:underline"
          title={t('chatFeatures.retrieval.openPassage')}
        >
          {passage.title || passage.url || passage.ref_id}
          {passage.origin === 'web' && <ExternalLink className="ml-1 inline h-3 w-3" aria-hidden />}
        </button>
        {passage.timestamp != null && (
          <TimestampBadge
            sourceId={passage.ref_id}
            seconds={passage.timestamp}
            speaker={passage.speaker}
            onOpen={() => open()}
          />
        )}
        {originKey && (
          <Badge variant="outline" className="text-[10px] font-normal">
            {t(originKey)}
          </Badge>
        )}
        {passage.score != null && <RelevanceScore score={passage.score} />}
      </div>
      {passage.content && (
        <p className="mt-1 line-clamp-3 text-xs text-muted-foreground">{passage.content}</p>
      )}
    </li>
  )
}

function Section({
  icon: Icon,
  label,
  defaultOpen = false,
  children,
}: {
  icon: typeof Brain
  label: string
  defaultOpen?: boolean
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <CollapsibleTrigger className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground">
        <ChevronRight className={cn('h-3 w-3 transition-transform', open && 'rotate-90')} aria-hidden />
        <Icon className="h-3.5 w-3.5" aria-hidden />
        {label}
      </CollapsibleTrigger>
      <CollapsibleContent className="pt-2">{children}</CollapsibleContent>
    </Collapsible>
  )
}

/**
 * What an answer rests on, under the answer (ADR-031): the model's reasoning,
 * the passages used with their relevance, the retrieval steps, and warnings
 * (low relevance, web search off).
 */
export function AnswerDetails({ meta, onReferenceClick, streaming = false }: AnswerDetailsProps) {
  const { t } = useTranslation()
  const passages = meta.passages ?? []
  const steps = meta.retrieval?.steps ?? []
  const modeKey = meta.retrieval ? MODE_LABELS[meta.retrieval.mode] : undefined
  const scored = passages.filter(p => p.score != null)
  const best = scored.length ? Math.max(...scored.map(p => p.score as number)) : null

  return (
    <div className="space-y-2" data-testid="answer-details">
      {meta.retrieval?.low_relevance && (
        <p
          role="status"
          className="flex items-start gap-2 rounded-md bg-warn-tint px-3 py-2 text-xs text-foreground"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-warn" aria-hidden />
          {t('chatFeatures.retrieval.lowRelevance')}
        </p>
      )}
      {(meta.notices ?? []).map(notice =>
        NOTICE_LABELS[notice] ? (
          <p key={notice} role="status" className="text-xs text-muted-foreground">
            {t(NOTICE_LABELS[notice])}
          </p>
        ) : null
      )}

      <div className="flex flex-wrap items-center gap-2">
        {modeKey && (
          <Badge variant="outline" className="gap-1 text-[10px] font-normal">
            <Gauge className="h-3 w-3" aria-hidden />
            {t(modeKey)}
          </Badge>
        )}
        {meta.route && (
          <Badge
            variant="outline"
            className="gap-1 text-[10px] font-normal"
            title={meta.route.reason || undefined}
          >
            <Route className="h-3 w-3" aria-hidden />
            {meta.route.tier === 'fast'
              ? t('chatFeatures.retrieval.routeFast', { model: meta.route.model_name || meta.route.model_id })
              : t('chatFeatures.retrieval.routeStrong', { model: meta.route.model_name || meta.route.model_id })}
          </Badge>
        )}
        {best != null && (
          <span className="text-[11px] text-muted-foreground">
            {t('chatFeatures.retrieval.bestScore', { score: Math.round(best * 100) })}
          </span>
        )}
      </div>

      {meta.thinking && (
        <Section
          icon={Brain}
          label={streaming ? t('chatFeatures.message.thinkingLive') : t('chatFeatures.message.thinking')}
          defaultOpen={streaming}
        >
          <div className="max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md border bg-muted px-3 py-2 text-xs text-muted-foreground">
            {meta.thinking}
          </div>
        </Section>
      )}

      {passages.length > 0 && (
        <Section
          icon={ListChecks}
          label={t('chatFeatures.retrieval.passagesUsed', { count: passages.length })}
        >
          <ol className="space-y-1.5">
            {passages.map((passage, index) => (
              <PassageRow
                key={`${passage.ref_id}-${passage.chunk_id ?? index}-${index}`}
                passage={passage}
                onReferenceClick={onReferenceClick}
              />
            ))}
          </ol>
        </Section>
      )}

      {steps.length > 0 && (
        <Section icon={Gauge} label={t('chatFeatures.retrieval.steps')}>
          <ol className="space-y-0.5 text-xs text-muted-foreground">
            {steps.map((step, index) => (
              <li key={`${step.kind}-${index}`}>
                <span className="font-medium text-foreground">
                  {STEP_LABELS[step.kind] ? t(STEP_LABELS[step.kind]) : step.kind}
                </span>
                {' — '}
                {step.detail}
              </li>
            ))}
          </ol>
        </Section>
      )}

      {(meta.memories ?? []).length > 0 && (
        <p className="text-[11px] text-muted-foreground">
          {t('chatFeatures.retrieval.memoriesUsed', { count: meta.memories!.length })}
        </p>
      )}
    </div>
  )
}

/** Whether an answer has anything worth showing in `AnswerDetails`. */
export function hasAnswerDetails(meta: ChatTurnMeta | null | undefined): meta is ChatTurnMeta {
  if (!meta) return false
  return Boolean(
    meta.thinking ||
      (meta.passages && meta.passages.length) ||
      meta.retrieval ||
      meta.route ||
      (meta.notices && meta.notices.length)
  )
}
