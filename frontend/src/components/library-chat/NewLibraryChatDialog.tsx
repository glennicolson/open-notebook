'use client'

import { useId, useState } from 'react'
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
import { useTranslation } from '@/lib/hooks/use-translation'
import { LibraryScope, WHOLE_LIBRARY_SCOPE } from '@/lib/types/library-chat'
import { ScopePicker } from './ScopePicker'
import { isScopeComplete, normalizeScope } from './scope'

interface NewLibraryChatDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Resolves once the session exists; a rejection keeps the dialog open. */
  onCreate: (scope: LibraryScope, title?: string) => Promise<unknown>
  isCreating?: boolean
}

export function NewLibraryChatDialog({ open, onOpenChange, onCreate, isCreating = false }: NewLibraryChatDialogProps) {
  const { t } = useTranslation()
  const titleId = useId()
  const [title, setTitle] = useState('')
  const [scope, setScope] = useState<LibraryScope>(WHOLE_LIBRARY_SCOPE)

  const reset = () => {
    setTitle('')
    setScope(WHOLE_LIBRARY_SCOPE)
  }

  const handleOpenChange = (next: boolean) => {
    if (!next) reset()
    onOpenChange(next)
  }

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!isScopeComplete(scope) || isCreating) return
    try {
      await onCreate(normalizeScope(scope), title.trim() || undefined)
      handleOpenChange(false)
    } catch {
      // The hook has already shown the reason; keep the choices for a retry.
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>{t('libraryChat.newChatTitle')}</DialogTitle>
          <DialogDescription>{t('libraryChat.newChatDesc')}</DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor={titleId}>{t('common.title')}</Label>
            <Input
              id={titleId}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={t('chat.sessionTitlePlaceholder')}
              autoComplete="off"
              maxLength={200}
            />
          </div>

          <ScopePicker value={scope} onChange={setScope} disabled={isCreating} />

          <DialogFooter className="gap-2 sm:gap-0">
            <Button type="button" variant="outline" onClick={() => handleOpenChange(false)}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" disabled={!isScopeComplete(scope) || isCreating}>
              {isCreating ? t('common.creating') : t('libraryChat.createChat')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
