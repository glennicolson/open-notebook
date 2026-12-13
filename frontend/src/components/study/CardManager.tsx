'use client'

import { useState } from 'react'
import { Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { CARD_STATE_KEYS } from '@/components/study/study-labels'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useCreateCard, useDeleteCard, useStudyCards, useUpdateCard } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { StudyCard } from '@/lib/types/study'
import { formatDate } from '@/lib/utils/date-locale'

/** A notebook's cards: add, edit, suspend or resume, delete. */
export function CardManager({ notebookId }: { notebookId: string }) {
  const { t, language } = useTranslation()
  const { data: cards, isLoading } = useStudyCards(notebookId)
  const update = useUpdateCard()
  const remove = useDeleteCard()
  const [editing, setEditing] = useState<StudyCard | 'new' | null>(null)
  const [deleting, setDeleting] = useState<StudyCard | null>(null)

  if (isLoading) {
    return (
      <div className="flex justify-center py-12">
        <LoadingSpinner />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">{t('study.cardCount', { count: cards?.length ?? 0 })}</p>
        <Button size="sm" onClick={() => setEditing('new')}>
          <Plus className="mr-2 size-4" />
          {t('study.addCard')}
        </Button>
      </div>

      {(!cards || cards.length === 0) && <p className="text-sm text-muted-foreground">{t('study.noCards')}</p>}

      <ul className="space-y-2">
        {(cards ?? []).map(card => (
          <li
            key={card.id}
            className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3"
          >
            <div className="min-w-0 flex-1">
              <p className="whitespace-pre-wrap text-sm font-medium">{card.front}</p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">{card.back}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <Badge variant="secondary">{t(CARD_STATE_KEYS[card.state])}</Badge>
                {card.suspended && <Badge variant="outline">{t('study.suspended')}</Badge>}
                {card.due && card.state !== 'new' && <span>{t('study.dueOn', { date: formatDate(card.due, language) })}</span>}
                <PassageLink passage={card} />
              </div>
            </div>
            <div className="flex shrink-0 gap-1">
              <Button variant="ghost" size="sm" aria-label={t('study.editCard')} onClick={() => setEditing(card)}>
                <Pencil className="size-4" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                aria-label={card.suspended ? t('study.resumeCard') : t('study.suspendCard')}
                disabled={update.isPending}
                onClick={() => update.mutate({ id: card.id, data: { suspended: !card.suspended } })}
              >
                {card.suspended ? <Play className="size-4" /> : <Pause className="size-4" />}
              </Button>
              <Button variant="ghost" size="sm" aria-label={t('study.deleteCard')} onClick={() => setDeleting(card)}>
                <Trash2 className="size-4" />
              </Button>
            </div>
          </li>
        ))}
      </ul>

      <Dialog open={editing !== null} onOpenChange={open => !open && setEditing(null)}>
        <DialogContent className="max-w-xl">
          {editing !== null && (
            <CardForm
              key={editing === 'new' ? 'new' : editing.id}
              notebookId={notebookId}
              card={editing === 'new' ? undefined : editing}
              onDone={() => setEditing(null)}
            />
          )}
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={!!deleting}
        onOpenChange={open => !open && setDeleting(null)}
        title={t('study.deleteCard')}
        description={t('study.deleteCardDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
      />
    </div>
  )
}

function CardForm({ notebookId, card, onDone }: { notebookId: string; card?: StudyCard; onDone: () => void }) {
  const { t } = useTranslation()
  const create = useCreateCard()
  const update = useUpdateCard()
  const [front, setFront] = useState(card?.front ?? '')
  const [back, setBack] = useState(card?.back ?? '')
  const pending = create.isPending || update.isPending
  const valid = front.trim().length > 0 && back.trim().length > 0

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!valid) return
    const data = { front: front.trim(), back: back.trim() }
    if (card) update.mutate({ id: card.id, data }, { onSuccess: onDone })
    else create.mutate({ notebook_id: notebookId, ...data }, { onSuccess: onDone })
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <DialogHeader>
        <DialogTitle>{card ? t('study.editCard') : t('study.addCard')}</DialogTitle>
        <DialogDescription>{t('study.cardFormDesc')}</DialogDescription>
      </DialogHeader>
      <div className="space-y-2">
        <Label htmlFor="card-front">{t('study.front')}</Label>
        <Textarea id="card-front" rows={3} maxLength={4000} value={front} onChange={event => setFront(event.target.value)} />
      </div>
      <div className="space-y-2">
        <Label htmlFor="card-back">{t('study.back')}</Label>
        <Textarea id="card-back" rows={4} maxLength={8000} value={back} onChange={event => setBack(event.target.value)} />
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={!valid || pending}>
          {t('common.save')}
        </Button>
      </DialogFooter>
    </form>
  )
}
