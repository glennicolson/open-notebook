'use client'

import { useEffect, useMemo, useState } from 'react'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { CommentComposer } from './CommentComposer'
import { CommentThreadView } from './CommentThreadView'
import { useCommentActions, useCommentThreads } from '@/lib/hooks/use-comments'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { CommentAnchor, CommentTarget, CommentThread } from '@/lib/api/comments'

export const TARGET_KIND_KEYS = {
  note: 'collab.comments.kindNote',
  source: 'collab.comments.kindSource',
  artifact: 'collab.comments.kindArtifact',
  chat_message: 'collab.comments.kindChat',
} as const

interface CommentThreadsPanelProps {
  notebookId: string
  /** One item's threads (with a box to start one); without, the whole notebook. */
  target?: CommentTarget
  /** A new comment is about this passage (sources). */
  anchor?: CommentAnchor | null
  /** Open this item (notebook-wide list). */
  onOpenTarget?: (thread: CommentThread) => void
  focusThreadId?: string | null
}

/** The threads on an item, or in a notebook, with resolved ones folded away. */
export function CommentThreadsPanel({
  notebookId,
  target,
  anchor,
  onOpenTarget,
  focusThreadId,
}: CommentThreadsPanelProps) {
  const { t } = useTranslation()
  const { data, isPending } = useCommentThreads(notebookId, target)
  const actions = useCommentActions(notebookId)
  const [showResolved, setShowResolved] = useState(false)

  const threads = useMemo(() => {
    const all = data?.threads ?? []
    return showResolved ? all : all.filter(th => !th.resolved || th.id === focusThreadId)
  }, [data, showResolved, focusThreadId])
  const resolvedCount = (data?.threads ?? []).filter(th => th.resolved).length
  const canComment = data?.can_comment ?? false

  useEffect(() => {
    if (!focusThreadId || !data) return
    document
      .getElementById(`comment-thread-${focusThreadId}`)
      ?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [focusThreadId, data])

  if (isPending) {
    return (
      <div className="flex justify-center py-6">
        <LoadingSpinner />
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {target && canComment && (
        <div className="space-y-2">
          {anchor?.quote && (
            <blockquote className="border-l-2 border-warn pl-2 text-xs text-muted-foreground">
              <span className="sr-only">{t('collab.comments.quotedPassage')}: </span>
              {anchor.quote}
            </blockquote>
          )}
          <CommentComposer
            notebookId={notebookId}
            placeholder={t('collab.comments.placeholder')}
            submitLabel={t('collab.comments.post')}
            pending={actions.create.isPending}
            autoFocus={!!anchor}
            onSubmit={(body, mentions) =>
              actions.create.mutateAsync({
                target_kind: target.kind,
                target_id: target.id,
                body,
                mentions,
                anchor: anchor ?? undefined,
              })
            }
          />
        </div>
      )}
      {!canComment && (data?.threads.length ?? 0) > 0 && (
        <p className="text-xs text-muted-foreground">{t('collab.comments.readOnly')}</p>
      )}
      {resolvedCount > 0 && (
        <div className="flex items-center gap-2">
          <Checkbox
            id={`show-resolved-${target?.id ?? notebookId}`}
            checked={showResolved}
            onCheckedChange={value => setShowResolved(value === true)}
          />
          <Label htmlFor={`show-resolved-${target?.id ?? notebookId}`} className="text-xs">
            {t('collab.comments.showResolved')} ({resolvedCount})
          </Label>
        </div>
      )}
      {threads.length === 0 ? (
        <p className="py-4 text-center text-sm text-muted-foreground">
          {target ? t('collab.comments.empty') : t('collab.comments.emptyNotebook')}
        </p>
      ) : (
        threads.map(thread => (
          <CommentThreadView
            key={thread.id}
            notebookId={notebookId}
            thread={thread}
            canComment={canComment}
            focused={thread.id === focusThreadId}
            header={
              target ? undefined : (
                <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span>{t(TARGET_KIND_KEYS[thread.target_kind])}</span>
                  {onOpenTarget && (thread.target_kind === 'note' || thread.target_kind === 'source') && (
                    <button
                      type="button"
                      className="text-fern hover:underline"
                      onClick={() => onOpenTarget(thread)}
                    >
                      {t('collab.comments.openItem')}
                    </button>
                  )}
                </div>
              )
            }
          />
        ))
      )}
    </div>
  )
}
