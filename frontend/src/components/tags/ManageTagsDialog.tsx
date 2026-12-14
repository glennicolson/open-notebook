'use client'

import { useId, useState } from 'react'
import { Edit2, Trash2 } from 'lucide-react'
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
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { normalizeTagName, useDeleteTag, useRenameTag, useTags } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { Tag } from '@/lib/types/organization'

// MAX_TAG_LENGTH in open_notebook/domain/organization.py
const MAX_TAG_LENGTH = 48

interface ManageTagsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** Rename or delete tags. Opened from the tag filter. */
export function ManageTagsDialog({ open, onOpenChange }: ManageTagsDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="sm:max-w-[480px] max-h-[85vh] overflow-y-auto"
        // Same guard as TagEditorDialog: the pages this opens on have their
        // own click targets and keyboard shortcuts (the sources page
        // navigates on Enter). Tab and Escape still reach the dialog itself.
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key !== 'Tab' && event.key !== 'Escape') event.stopPropagation()
        }}
      >
        {open && <ManageTags onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function ManageTags({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const { data: tags, isLoading } = useTags()
  const deleteTag = useDeleteTag()
  const [renaming, setRenaming] = useState<Tag | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Tag | null>(null)

  if (renaming) {
    return (
      <RenameTagForm
        // A fresh form per tag, so the field never carries over.
        key={renaming.id}
        tag={renaming}
        onDone={() => setRenaming(null)}
      />
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('organization.manageTags')}</DialogTitle>
        <DialogDescription>{t('organization.manageTagsDesc')}</DialogDescription>
      </DialogHeader>

      {isLoading ? (
        <div className="flex justify-center py-6">
          <LoadingSpinner />
        </div>
      ) : !tags || tags.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('organization.noTagsYet')}</p>
      ) : (
        <ul className="space-y-2" aria-label={t('organization.tags')}>
          {tags.map((tag) => (
            <li
              key={tag.id}
              className="flex items-center justify-between gap-3 rounded-md border p-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{tag.name}</p>
                <p className="text-xs text-muted-foreground">
                  {t('organization.tagUsage', {
                    notebooks: tag.notebook_count,
                    sources: tag.source_count,
                    notes: tag.note_count,
                  })}
                </p>
              </div>
              <div className="flex shrink-0 gap-1">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setRenaming(tag)}
                  aria-label={t('organization.renameTag', { name: tag.name })}
                >
                  <Edit2 className="h-4 w-4" aria-hidden />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-destructive hover:text-destructive"
                  onClick={() => setDeleteTarget(tag)}
                  aria-label={t('organization.deleteTag', { name: tag.name })}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          {t('common.close')}
        </Button>
      </DialogFooter>

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
        title={t('organization.deleteTag', { name: deleteTarget?.name ?? '' })}
        description={t('organization.deleteTagConfirm', { name: deleteTarget?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteTag.isPending}
        onConfirm={() => {
          if (!deleteTarget) return
          deleteTag.mutate(deleteTarget.id, { onSettled: () => setDeleteTarget(null) })
        }}
      />
    </>
  )
}

function RenameTagForm({ tag, onDone }: { tag: Tag; onDone: () => void }) {
  const { t } = useTranslation()
  const nameId = useId()
  const hintId = useId()
  const [name, setName] = useState(tag.name)
  const renameTag = useRenameTag()
  const normalized = normalizeTagName(name)

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!normalized || renameTag.isPending) return
    if (normalized === tag.name) {
      onDone()
      return
    }
    // A name another tag already has is the API's 409; the hook reports it
    // and the form stays open for another try.
    renameTag.mutate({ id: tag.id, name: normalized }, { onSuccess: onDone })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle className="break-words">
          {t('organization.renameTag', { name: tag.name })}
        </DialogTitle>
        <DialogDescription>{t('organization.manageTagsDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor={nameId}>{t('common.name')} *</Label>
          <Input
            id={nameId}
            value={name}
            onChange={(event) => setName(event.target.value)}
            autoComplete="off"
            maxLength={MAX_TAG_LENGTH}
            aria-describedby={hintId}
            disabled={renameTag.isPending}
          />
          <p id={hintId} className="text-xs text-muted-foreground">
            {t('organization.tagNameHint')}
          </p>
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onDone} disabled={renameTag.isPending}>
            {t('common.back')}
          </Button>
          <Button type="submit" disabled={!normalized || renameTag.isPending}>
            {renameTag.isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
