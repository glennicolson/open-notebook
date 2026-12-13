'use client'

import { useId, useState } from 'react'
import { Edit2, Plus, Trash2 } from 'lucide-react'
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
import { CheckboxList } from '@/components/ui/checkbox-list'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import {
  useCollections,
  useCreateCollection,
  useDeleteCollection,
  useUpdateCollection,
} from '@/lib/hooks/use-collections'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { Collection } from '@/lib/types/organization'

interface ManageCollectionsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ManageCollectionsDialog({ open, onOpenChange }: ManageCollectionsDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[560px] max-h-[85vh] overflow-y-auto">
        {open && <ManageCollections onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

// What the form is editing: a new collection, or an existing one.
type Editing = { mode: 'create' } | { mode: 'edit'; collection: Collection }

function ManageCollections({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const { data: collections, isLoading } = useCollections()
  const deleteCollection = useDeleteCollection()
  const [editing, setEditing] = useState<Editing | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Collection | null>(null)

  if (editing) {
    return (
      <CollectionForm
        // A fresh form per collection, so fields never carry over.
        key={editing.mode === 'edit' ? editing.collection.id : 'new'}
        editing={editing}
        onDone={() => setEditing(null)}
      />
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('organization.collectionsTitle')}</DialogTitle>
        <DialogDescription>{t('organization.collectionsDesc')}</DialogDescription>
      </DialogHeader>

      {isLoading ? (
        <div className="flex justify-center py-6">
          <LoadingSpinner />
        </div>
      ) : !collections || collections.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('organization.noCollections')}</p>
      ) : (
        <ul className="space-y-2">
          {collections.map((collection) => (
            <li
              key={collection.id}
              className="flex items-center justify-between gap-3 rounded-md border p-3"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{collection.name}</p>
                {collection.description && (
                  <p className="truncate text-xs text-muted-foreground">{collection.description}</p>
                )}
                <p className="text-xs text-muted-foreground">
                  {t('organization.collectionNotebookCount', { count: collection.notebook_ids.length })}
                </p>
              </div>
              <div className="flex shrink-0 gap-1">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setEditing({ mode: 'edit', collection })}
                  aria-label={t('organization.editCollection', { name: collection.name })}
                >
                  <Edit2 className="h-4 w-4" aria-hidden />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-destructive hover:text-destructive"
                  onClick={() => setDeleteTarget(collection)}
                  aria-label={t('organization.deleteCollection', { name: collection.name })}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <DialogFooter className="gap-2 sm:gap-0">
        <Button variant="outline" onClick={onClose}>
          {t('common.close')}
        </Button>
        <Button onClick={() => setEditing({ mode: 'create' })}>
          <Plus className="h-4 w-4 mr-2" aria-hidden />
          {t('organization.newCollection')}
        </Button>
      </DialogFooter>

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null)
        }}
        title={t('organization.deleteCollection', { name: deleteTarget?.name ?? '' })}
        description={t('organization.deleteCollectionConfirm', { name: deleteTarget?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteCollection.isPending}
        onConfirm={() => {
          if (!deleteTarget) return
          deleteCollection.mutate(deleteTarget.id, { onSettled: () => setDeleteTarget(null) })
        }}
      />
    </>
  )
}

function CollectionForm({ editing, onDone }: { editing: Editing; onDone: () => void }) {
  const { t } = useTranslation()
  const nameId = useId()
  const descriptionId = useId()
  const existing = editing.mode === 'edit' ? editing.collection : null
  const [name, setName] = useState(existing?.name ?? '')
  const [description, setDescription] = useState(existing?.description ?? '')
  const [notebookIds, setNotebookIds] = useState<string[]>(existing?.notebook_ids ?? [])
  const { data: notebooks, isLoading: notebooksLoading } = useNotebooks(false)
  const createCollection = useCreateCollection()
  const updateCollection = useUpdateCollection()
  const isPending = createCollection.isPending || updateCollection.isPending

  const toggleNotebook = (id: string) =>
    setNotebookIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed || isPending) return
    const data = { name: trimmed, description: description.trim(), notebook_ids: notebookIds }
    if (existing) {
      updateCollection.mutate({ id: existing.id, data }, { onSuccess: onDone })
    } else {
      createCollection.mutate(data, { onSuccess: onDone })
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {existing ? t('organization.editCollection', { name: existing.name }) : t('organization.newCollection')}
        </DialogTitle>
        <DialogDescription>{t('organization.collectionsDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor={nameId}>{t('common.name')} *</Label>
          <Input
            id={nameId}
            value={name}
            onChange={(event) => setName(event.target.value)}
            autoComplete="off"
            maxLength={120}
            disabled={isPending}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={descriptionId}>{t('common.description')}</Label>
          <Input
            id={descriptionId}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            autoComplete="off"
            maxLength={500}
            disabled={isPending}
          />
        </div>
        <div className="space-y-2" role="group" aria-label={t('organization.collectionMembers')}>
          <span className="text-sm font-medium leading-none">{t('organization.collectionMembers')}</span>
          <CheckboxList
            items={(notebooks ?? []).map((notebook) => ({ id: notebook.id, title: notebook.name }))}
            selectedIds={notebookIds}
            onToggle={toggleNotebook}
            loading={notebooksLoading}
            emptyMessage={t('libraryChat.noNotebooks')}
          />
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onDone} disabled={isPending}>
            {t('common.back')}
          </Button>
          <Button type="submit" disabled={!name.trim() || isPending}>
            {isPending ? t('common.saving') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
