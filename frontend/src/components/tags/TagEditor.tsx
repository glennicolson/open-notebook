'use client'

import { useId, useMemo, useState } from 'react'
import { Plus, X } from 'lucide-react'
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
import { Badge } from '@/components/ui/badge'
import { normalizeTagName, useItemTags, useSetItemTags, useTags } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { TaggableType } from '@/lib/types/organization'

const MAX_SUGGESTIONS = 8

interface TagEditorProps {
  /** Tags currently on the item. */
  value: string[]
  onChange: (tags: string[]) => void
  /** Existing tag names offered while typing. */
  suggestions?: string[]
  disabled?: boolean
}

/**
 * Add tags by typing (Enter or comma), pick from existing ones, remove with
 * the chip's button. Names are lower-cased, as the server stores them.
 */
export function TagEditor({ value, onChange, suggestions = [], disabled = false }: TagEditorProps) {
  const { t } = useTranslation()
  const inputId = useId()
  const [draft, setDraft] = useState('')

  const addTag = (raw: string) => {
    const name = normalizeTagName(raw)
    if (name && !value.includes(name)) onChange([...value, name])
    setDraft('')
  }

  const removeTag = (name: string) => onChange(value.filter((tag) => tag !== name))

  const matching = useMemo(() => {
    const query = normalizeTagName(draft)
    return suggestions
      .filter((name) => !value.includes(name) && (!query || name.includes(query)))
      .slice(0, MAX_SUGGESTIONS)
  }, [draft, suggestions, value])

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' || event.key === ',') {
      // Enter must add the tag, not submit a surrounding form.
      event.preventDefault()
      addTag(draft)
    } else if (event.key === 'Backspace' && !draft && value.length > 0) {
      removeTag(value[value.length - 1])
    }
  }

  return (
    <div className="space-y-3">
      {value.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('organization.noTagsYet')}</p>
      ) : (
        <ul className="flex flex-wrap gap-1.5" aria-label={t('organization.tags')}>
          {value.map((tag) => (
            <li key={tag}>
              <Badge variant="secondary" className="gap-1 pr-1">
                <span>{tag}</span>
                <button
                  type="button"
                  onClick={() => removeTag(tag)}
                  disabled={disabled}
                  className="rounded-sm p-0.5 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
                  aria-label={t('organization.removeTag', { tag })}
                >
                  <X className="h-3 w-3" aria-hidden />
                </button>
              </Badge>
            </li>
          ))}
        </ul>
      )}

      <div className="space-y-2">
        <Label htmlFor={inputId}>{t('organization.addTag')}</Label>
        <div className="flex gap-2">
          <Input
            id={inputId}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={t('organization.addTagPlaceholder')}
            autoComplete="off"
            maxLength={60}
            disabled={disabled}
          />
          <Button
            type="button"
            variant="outline"
            onClick={() => addTag(draft)}
            disabled={disabled || !normalizeTagName(draft)}
          >
            <Plus className="h-4 w-4 mr-2" aria-hidden />
            {t('common.add')}
          </Button>
        </div>
      </div>

      {matching.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs text-muted-foreground">{t('organization.existingTags')}</p>
          <ul className="flex flex-wrap gap-1.5">
            {matching.map((name) => (
              <li key={name}>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-6 px-2 text-xs font-normal"
                  onClick={() => addTag(name)}
                  disabled={disabled}
                >
                  {name}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

interface TagEditorDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  itemId: string
  itemType: TaggableType
  /** Shown in the description so it is clear what is being tagged. */
  itemName: string
}

export function TagEditorDialog({ open, onOpenChange, itemId, itemType, itemName }: TagEditorDialogProps) {
  const { t } = useTranslation()

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="sm:max-w-[440px]"
        // The dialog is often rendered inside a clickable card or on a page
        // with its own keyboard shortcuts; neither should react to what
        // happens in here. Tab and Escape still reach the dialog itself.
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key !== 'Tab' && event.key !== 'Escape') event.stopPropagation()
        }}
      >
        <DialogHeader>
          <DialogTitle>{t('organization.editTags')}</DialogTitle>
          <DialogDescription className="break-words">
            {itemName}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <TagEditorForm itemId={itemId} itemType={itemType} onDone={() => onOpenChange(false)} />
        )}
      </DialogContent>
    </Dialog>
  )
}

// Mounted while the dialog is open, so each opening starts from the item's
// current tags.
function TagEditorForm({
  itemId,
  itemType,
  onDone,
}: {
  itemId: string
  itemType: TaggableType
  onDone: () => void
}) {
  const { t } = useTranslation()
  const currentTags = useItemTags(itemId, itemType)
  const { data: allTags } = useTags()
  const setItemTags = useSetItemTags()
  // null until edited: the assignments can still be loading when this mounts.
  const [edited, setEdited] = useState<string[] | null>(null)
  const tags = edited ?? currentTags

  const suggestions = useMemo(() => (allTags ?? []).map((tag) => tag.name), [allTags])

  const handleSave = () => {
    if (edited === null) {
      onDone()
      return
    }
    setItemTags.mutate({ itemId, tags: edited }, { onSuccess: onDone })
  }

  return (
    <>
      <TagEditor
        value={tags}
        onChange={setEdited}
        suggestions={suggestions}
        disabled={setItemTags.isPending}
      />
      <DialogFooter className="gap-2 sm:gap-0">
        <Button type="button" variant="outline" onClick={onDone} disabled={setItemTags.isPending}>
          {t('common.cancel')}
        </Button>
        <Button type="button" onClick={handleSave} disabled={setItemTags.isPending}>
          {setItemTags.isPending ? t('common.saving') : t('common.save')}
        </Button>
      </DialogFooter>
    </>
  )
}
