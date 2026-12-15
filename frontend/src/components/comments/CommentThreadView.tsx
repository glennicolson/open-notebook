'use client'

import { useState, type ReactNode } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { CheckCircle2, MoreHorizontal, Pencil, RotateCcw, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { CommentComposer } from './CommentComposer'
import { useCommentActions } from '@/lib/hooks/use-comments'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getDateLocale } from '@/lib/utils/date-locale'
import type { CommentItem, CommentThread } from '@/lib/api/comments'
import { cn } from '@/lib/utils'

/** The text of a comment, with @mentions of real people set apart. */
export function CommentBody({ comment }: { comment: CommentItem }) {
  const names = new Set(comment.mentions.map(m => m.username))
  const parts: ReactNode[] = []
  const pattern = /@([\w.-]+)/g
  let last = 0
  for (const match of comment.body.matchAll(pattern)) {
    const start = match.index ?? 0
    if (!names.has(match[1])) continue
    parts.push(comment.body.slice(last, start))
    parts.push(
      <span key={start} className="rounded-sm bg-fern-tint px-0.5 font-medium text-fern">
        {match[0]}
      </span>
    )
    last = start + match[0].length
  }
  parts.push(comment.body.slice(last))
  return <p className="whitespace-pre-wrap break-words text-sm">{parts}</p>
}

function when(value: string | null | undefined, language: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return formatDistanceToNow(date, { addSuffix: true, locale: getDateLocale(language) })
}

interface CommentRowProps {
  notebookId: string
  comment: CommentItem
  canComment: boolean
}

function CommentRow({ notebookId, comment, canComment }: CommentRowProps) {
  const { t, language } = useTranslation()
  const actions = useCommentActions(notebookId)
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const showMenu = canComment && (comment.can_edit || comment.can_delete)

  return (
    <div className="space-y-1" data-testid="comment">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">
          {comment.author_name || t('collab.comments.someone')}
        </span>
        <span>{when(comment.created, language)}</span>
        {comment.edited_at && <span>{t('collab.comments.edited')}</span>}
        {showMenu && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="ml-auto h-6 w-6 p-0"
                aria-label={t('collab.comments.actions')}
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {comment.can_edit && (
                <DropdownMenuItem onClick={() => setEditing(true)}>
                  <Pencil className="mr-2 h-3.5 w-3.5" />
                  {t('collab.comments.edit')}
                </DropdownMenuItem>
              )}
              {comment.can_delete && (
                <DropdownMenuItem className="text-destructive" onClick={() => setConfirm(true)}>
                  <Trash2 className="mr-2 h-3.5 w-3.5" />
                  {t('collab.comments.delete')}
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {editing ? (
        <CommentComposer
          notebookId={notebookId}
          placeholder={t('collab.comments.placeholder')}
          submitLabel={t('collab.comments.save')}
          initialBody={comment.body}
          initialMentions={comment.mentions}
          pending={actions.edit.isPending}
          autoFocus
          onCancel={() => setEditing(false)}
          onSubmit={async (body, mentions) => {
            await actions.edit.mutateAsync({ id: comment.id, body, mentions })
            setEditing(false)
          }}
        />
      ) : (
        <CommentBody comment={comment} />
      )}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t('collab.comments.deleteTitle')}
        description={t('collab.comments.deleteDesc')}
        confirmText={t('collab.comments.delete')}
        confirmVariant="destructive"
        isLoading={actions.remove.isPending}
        onConfirm={() => actions.remove.mutate(comment.id, { onSuccess: () => setConfirm(false) })}
      />
    </div>
  )
}

interface CommentThreadViewProps {
  notebookId: string
  thread: CommentThread
  canComment: boolean
  /** Shown above the thread (what it is about), in a notebook-wide list. */
  header?: ReactNode
  focused?: boolean
}

/** One discussion: its first comment, the replies, and reply/resolve. */
export function CommentThreadView({
  notebookId,
  thread,
  canComment,
  header,
  focused = false,
}: CommentThreadViewProps) {
  const { t } = useTranslation()
  const actions = useCommentActions(notebookId)
  const [replying, setReplying] = useState(false)

  return (
    <article
      id={`comment-thread-${thread.id}`}
      data-testid="comment-thread"
      className={cn(
        'space-y-3 rounded-md border border-border bg-card p-3',
        thread.resolved && 'opacity-75',
        focused && 'ring-2 ring-ring'
      )}
    >
      {header}
      {thread.anchor?.quote && (
        <blockquote className="border-l-2 border-warn pl-2 text-xs text-muted-foreground">
          <span className="sr-only">{t('collab.comments.quotedPassage')}: </span>
          {thread.anchor.quote}
        </blockquote>
      )}
      {thread.resolved && (
        <Badge variant="outline" className="gap-1">
          <CheckCircle2 className="h-3 w-3" />
          {t('collab.comments.resolved')}
        </Badge>
      )}
      <CommentRow notebookId={notebookId} comment={thread} canComment={canComment} />
      {thread.replies.length > 0 && (
        <div className="space-y-3 border-l border-border pl-3">
          {thread.replies.map(reply => (
            <CommentRow key={reply.id} notebookId={notebookId} comment={reply} canComment={canComment} />
          ))}
        </div>
      )}
      {canComment && (
        <div className="space-y-2">
          {replying ? (
            <CommentComposer
              notebookId={notebookId}
              placeholder={t('collab.comments.replyPlaceholder')}
              submitLabel={t('collab.comments.reply')}
              pending={actions.reply.isPending}
              autoFocus
              onCancel={() => setReplying(false)}
              onSubmit={async (body, mentions) => {
                await actions.reply.mutateAsync({ id: thread.id, body, mentions })
                setReplying(false)
              }}
            />
          ) : (
            <div className="flex gap-1">
              <Button variant="ghost" size="sm" className="h-7 px-2" onClick={() => setReplying(true)}>
                {t('collab.comments.reply')}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 gap-1 px-2"
                disabled={actions.setResolved.isPending}
                onClick={() => actions.setResolved.mutate({ id: thread.id, resolved: !thread.resolved })}
              >
                {thread.resolved ? (
                  <>
                    <RotateCcw className="h-3.5 w-3.5" />
                    {t('collab.comments.reopen')}
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    {t('collab.comments.resolve')}
                  </>
                )}
              </Button>
            </div>
          )}
        </div>
      )}
    </article>
  )
}
