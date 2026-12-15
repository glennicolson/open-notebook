'use client'

import { useState } from 'react'
import { useRouter, useSearchParams, usePathname } from 'next/navigation'
import { MessageSquare } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { CommentThreadsPanel } from './CommentThreadsPanel'
import { useCommentCounts } from '@/lib/hooks/use-comments'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { CommentAnchor, CommentTarget, CommentThread } from '@/lib/api/comments'
import { cn } from '@/lib/utils'

/** Open threads on one item, from the notebook's counts. */
export function useOpenCommentCount(notebookId: string, target: CommentTarget): number {
  const { data } = useCommentCounts(notebookId, !!notebookId)
  return data?.find(c => c.target_kind === target.kind && c.target_id === target.id)?.open ?? 0
}

interface CommentsDialogProps {
  notebookId: string
  target: CommentTarget
  open: boolean
  onOpenChange: (open: boolean) => void
  anchor?: CommentAnchor | null
}

/** An item's comments in a dialog (a note, an artifact, a chat answer, a passage). */
export function CommentsDialog({ notebookId, target, open, onOpenChange, anchor }: CommentsDialogProps) {
  const { t } = useTranslation()
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85vh] max-w-lg flex-col">
        <DialogHeader>
          <DialogTitle>{t('collab.comments.title')}</DialogTitle>
          <DialogDescription className="sr-only">{t('collab.comments.title')}</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {open && <CommentThreadsPanel notebookId={notebookId} target={target} anchor={anchor} />}
        </div>
      </DialogContent>
    </Dialog>
  )
}

interface CommentsButtonProps {
  notebookId: string
  target: CommentTarget
  /** Just the icon and count (chat answers). */
  compact?: boolean
  className?: string
}

/** A button that shows how many open threads an item has and opens them. */
export function CommentsButton({ notebookId, target, compact = false, className }: CommentsButtonProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const count = useOpenCommentCount(notebookId, target)
  if (!notebookId) return null
  const label = count > 0 ? t('collab.comments.buttonWithCount', { count }) : t('collab.comments.button')
  return (
    <>
      <Button
        type="button"
        variant={compact ? 'ghost' : 'outline'}
        size="sm"
        className={cn(compact ? 'h-7 gap-1 px-2' : 'gap-2', className)}
        aria-label={label}
        title={label}
        onClick={() => setOpen(true)}
      >
        <MessageSquare className={compact ? 'h-3.5 w-3.5' : 'h-4 w-4'} />
        {compact ? count > 0 && <span className="text-xs">{count}</span> : label}
      </Button>
      <CommentsDialog notebookId={notebookId} target={target} open={open} onOpenChange={setOpen} />
    </>
  )
}

/**
 * Every thread in a notebook. Opens by itself when the page URL carries
 * `?comment=<thread id>` (the notification bell links there).
 */
export function NotebookCommentsButton({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const focus = searchParams?.get('comment') ?? null
  const [opened, setOpened] = useState(false)
  // A `?comment=` link opens the list; closing it drops the parameter.
  const open = opened || !!focus
  const { openModal } = useModalManager()
  const { data } = useCommentCounts(notebookId, !!notebookId)
  const total = (data ?? []).reduce((sum, c) => sum + c.open, 0)

  const onOpenChange = (next: boolean) => {
    setOpened(next)
    if (!next && focus) {
      const params = new URLSearchParams(searchParams?.toString() || '')
      params.delete('comment')
      const query = params.toString()
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false })
    }
  }

  const openTarget = (thread: CommentThread) => {
    if (thread.target_kind === 'note') {
      onOpenChange(false)
      openModal('note', thread.target_id)
    } else if (thread.target_kind === 'source') {
      onOpenChange(false)
      const { start, end } = thread.anchor ?? {}
      openModal(
        'source',
        thread.target_id,
        typeof start === 'number' && typeof end === 'number' ? { start, end } : undefined
      )
    }
  }

  const label = total > 0 ? t('collab.comments.buttonWithCount', { count: total }) : t('collab.comments.button')
  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="gap-2"
        aria-label={label}
        onClick={() => setOpened(true)}
        data-testid="notebook-comments-button"
      >
        <MessageSquare className="h-4 w-4" />
        <span className="hidden sm:inline">{label}</span>
      </Button>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="flex max-h-[85vh] max-w-xl flex-col">
          <DialogHeader>
            <DialogTitle>{t('collab.comments.notebookTitle')}</DialogTitle>
            <DialogDescription>{t('collab.comments.notebookDesc')}</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto pr-1">
            {open && (
              <CommentThreadsPanel
                notebookId={notebookId}
                focusThreadId={focus}
                onOpenTarget={openTarget}
              />
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}
