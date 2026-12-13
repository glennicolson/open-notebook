'use client'

import { useState } from 'react'
import { Check, Edit2, MessageSquare, Plus, Trash2, X } from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getDateLocale } from '@/lib/utils/date-locale'
import { cn } from '@/lib/utils'
import { LibraryChatSession, LibraryScope } from '@/lib/types/library-chat'

interface LibraryChatSessionListProps {
  sessions: LibraryChatSession[]
  currentSessionId: string | null
  loading: boolean
  /** True while an answer streams: switching threads then would mix them up. */
  disabled?: boolean
  scopeLabel: (scope: LibraryScope) => string
  onNew: () => void
  onSelect: (sessionId: string) => void
  onRename: (sessionId: string, title: string) => void
  onDelete: (sessionId: string) => void
}

export function LibraryChatSessionList({
  sessions,
  currentSessionId,
  loading,
  disabled = false,
  scopeLabel,
  onNew,
  onSelect,
  onRename,
  onDelete,
}: LibraryChatSessionListProps) {
  const { t, language } = useTranslation()
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [deleteId, setDeleteId] = useState<string | null>(null)

  const saveEdit = () => {
    const title = editTitle.trim()
    if (editingId && title) onRename(editingId, title)
    setEditingId(null)
    setEditTitle('')
  }

  const cancelEdit = () => {
    setEditingId(null)
    setEditTitle('')
  }

  return (
    <>
      <Card className="flex h-full flex-col overflow-hidden">
        <CardHeader className="pb-3 flex-shrink-0">
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.13em] text-muted-foreground">
              <span aria-hidden className="h-3.5 w-[3px] rounded-full bg-teal" />
              {t('chat.sessions')}
            </CardTitle>
            <Button size="sm" onClick={onNew} disabled={disabled}>
              <Plus className="h-4 w-4 mr-2" aria-hidden />
              {t('libraryChat.newChat')}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="flex-1 min-h-0 overflow-y-auto">
          {loading ? (
            <div className="flex justify-center py-8">
              <LoadingSpinner />
            </div>
          ) : sessions.length === 0 ? (
            <div className="py-8 text-center text-muted-foreground">
              <MessageSquare className="mx-auto mb-4 h-12 w-12 opacity-50" aria-hidden />
              <p className="text-sm">{t('chat.noSessions')}</p>
              <p className="mt-2 text-xs">{t('libraryChat.noSessionsHint')}</p>
            </div>
          ) : (
            <ul className="space-y-2">
              {sessions.map((session) => {
                const isCurrent = session.id === currentSessionId
                return (
                  <li
                    key={session.id}
                    className={cn(
                      'rounded-lg border p-3 transition-colors',
                      isCurrent ? 'border-primary bg-primary/10' : 'hover:bg-muted'
                    )}
                  >
                    {editingId === session.id ? (
                      <div className="space-y-2">
                        <Input
                          value={editTitle}
                          onChange={(event) => setEditTitle(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') saveEdit()
                            if (event.key === 'Escape') cancelEdit()
                          }}
                          aria-label={t('common.title')}
                          maxLength={200}
                          autoFocus
                        />
                        <div className="flex gap-2">
                          <Button size="sm" onClick={saveEdit} aria-label={t('common.save')}>
                            <Check className="h-3 w-3" aria-hidden />
                          </Button>
                          <Button size="sm" variant="outline" onClick={cancelEdit} aria-label={t('common.cancel')}>
                            <X className="h-3 w-3" aria-hidden />
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          className="min-w-0 flex-1 rounded-sm text-left outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed"
                          onClick={() => onSelect(session.id)}
                          disabled={disabled}
                          aria-current={isCurrent ? 'true' : undefined}
                        >
                          <span className="block truncate text-sm font-medium">{session.title}</span>
                          <Badge variant="outline" className="mt-1 max-w-full truncate text-xs font-normal">
                            {scopeLabel(session.scope)}
                          </Badge>
                          <span className="mt-1 block text-xs text-muted-foreground">
                            {formatDistanceToNow(new Date(session.updated || session.created), {
                              addSuffix: true,
                              locale: getDateLocale(language),
                            })}
                          </span>
                        </button>
                        <div className="flex shrink-0 gap-1">
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-6 w-6 p-0"
                            onClick={() => {
                              setEditingId(session.id)
                              setEditTitle(session.title)
                            }}
                            aria-label={`${t('common.edit')}: ${session.title}`}
                          >
                            <Edit2 className="h-3 w-3" aria-hidden />
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-6 w-6 p-0"
                            onClick={() => setDeleteId(session.id)}
                            disabled={disabled && isCurrent}
                            aria-label={`${t('common.delete')}: ${session.title}`}
                          >
                            <Trash2 className="h-3 w-3" aria-hidden />
                          </Button>
                        </div>
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      <ConfirmDialog
        open={deleteId !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteId(null)
        }}
        title={t('chat.deleteSession')}
        description={t('chat.deleteSessionDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        onConfirm={() => {
          if (deleteId) onDelete(deleteId)
          setDeleteId(null)
        }}
      />
    </>
  )
}
