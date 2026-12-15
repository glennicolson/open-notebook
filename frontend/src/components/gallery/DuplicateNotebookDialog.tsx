'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Checkbox } from '@/components/ui/checkbox'
import { useDuplicateNotebook } from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'

interface DuplicateNotebookDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
  notebookName: string
  /** Someone else's notebook (a featured one): their chats stay with them. */
  fromGallery?: boolean
}

/** Copy a notebook into your own space: sources with their files, notes, Studio. */
export function DuplicateNotebookDialog({
  open,
  onOpenChange,
  notebookId,
  notebookName,
  fromGallery = false,
}: DuplicateNotebookDialogProps) {
  const { t } = useTranslation()
  const router = useRouter()
  const duplicate = useDuplicateNotebook()
  const [name, setName] = useState('')
  const [includeChats, setIncludeChats] = useState(true)

  const close = (next: boolean) => {
    if (!next) {
      setName('')
      setIncludeChats(true)
    }
    onOpenChange(next)
  }

  const submit = () => {
    duplicate.mutate(
      {
        notebookId,
        data: { name: name.trim() || undefined, include_chats: fromGallery ? false : includeChats },
      },
      {
        onSuccess: (copy) => {
          close(false)
          router.push(`/notebooks/${encodeURIComponent(copy.notebook_id)}`)
        },
      }
    )
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t('collab.gallery.duplicateTitle')}</DialogTitle>
          <DialogDescription>{t('collab.gallery.duplicateDescription')}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="duplicate-name">{t('collab.gallery.copyName')}</Label>
            <Input
              id="duplicate-name"
              value={name}
              maxLength={200}
              onChange={(event) => setName(event.target.value)}
              placeholder={t('collab.gallery.copyNamePlaceholder', { name: notebookName })}
            />
          </div>
          {fromGallery ? (
            <p className="text-sm text-muted-foreground">{t('collab.gallery.chatsStayPersonal')}</p>
          ) : (
            <label className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={includeChats}
                onCheckedChange={(value) => setIncludeChats(value === true)}
                aria-label={t('collab.gallery.includeChats')}
              />
              {t('collab.gallery.includeChats')}
            </label>
          )}
          <p className="text-xs text-muted-foreground">{t('collab.gallery.notCopied')}</p>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => close(false)}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={duplicate.isPending}>
            {duplicate.isPending ? t('collab.gallery.copying') : t('collab.gallery.makeCopy')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
