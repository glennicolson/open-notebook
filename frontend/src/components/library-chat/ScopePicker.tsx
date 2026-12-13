'use client'

import { useId } from 'react'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Label } from '@/components/ui/label'
import { CheckboxList } from '@/components/ui/checkbox-list'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTags } from '@/lib/hooks/use-tags'
import { useCollections } from '@/lib/hooks/use-collections'
import { useTranslation } from '@/lib/hooks/use-translation'
import { LibraryScope, LibraryScopeKind } from '@/lib/types/library-chat'

interface ScopePickerProps {
  value: LibraryScope
  onChange: (scope: LibraryScope) => void
  disabled?: boolean
}

/**
 * Chooses what a library chat can draw on: everything, hand-picked notebooks,
 * the notebooks carrying a tag, or a collection.
 */
export function ScopePicker({ value, onChange, disabled = false }: ScopePickerProps) {
  const { t } = useTranslation()
  const baseId = useId()
  const { data: notebooks, isLoading: notebooksLoading } = useNotebooks(false)
  const { data: tags } = useTags()
  const { data: collections } = useCollections()

  const kinds: { kind: LibraryScopeKind; label: string }[] = [
    { kind: 'library', label: t('libraryChat.scopeLibrary') },
    { kind: 'notebooks', label: t('libraryChat.scopeNotebooks') },
    { kind: 'tag', label: t('libraryChat.scopeTag') },
    { kind: 'collection', label: t('libraryChat.scopeCollection') },
  ]

  const toggleNotebook = (id: string) => {
    const ids = value.notebook_ids.includes(id)
      ? value.notebook_ids.filter((x) => x !== id)
      : [...value.notebook_ids, id]
    onChange({ ...value, notebook_ids: ids })
  }

  return (
    <div className="space-y-3" role="group" aria-labelledby={`${baseId}-legend`}>
      <span id={`${baseId}-legend`} className="text-sm font-medium leading-none">
        {t('libraryChat.scopeLegend')}
      </span>
      <RadioGroup
        value={value.kind}
        onValueChange={(kind) => onChange({ ...value, kind: kind as LibraryScopeKind })}
        disabled={disabled}
        aria-labelledby={`${baseId}-legend`}
      >
        {kinds.map(({ kind, label }) => (
          <div key={kind} className="flex items-center space-x-2">
            <RadioGroupItem value={kind} id={`${baseId}-${kind}`} />
            <Label htmlFor={`${baseId}-${kind}`} className="font-normal cursor-pointer">
              {label}
            </Label>
          </div>
        ))}
      </RadioGroup>

      {value.kind === 'library' && (
        <p className="text-xs text-muted-foreground">{t('libraryChat.scopeLibraryHint')}</p>
      )}

      {value.kind === 'notebooks' && (
        <div role="group" aria-label={t('libraryChat.scopeNotebooks')}>
          <CheckboxList
            items={(notebooks ?? []).map((nb) => ({
              id: nb.id,
              title: nb.name,
              description: nb.description || undefined,
            }))}
            selectedIds={value.notebook_ids}
            onToggle={disabled ? () => {} : toggleNotebook}
            loading={notebooksLoading}
            emptyMessage={t('libraryChat.noNotebooks')}
          />
        </div>
      )}

      {value.kind === 'tag' && (
        (tags ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('libraryChat.noTags')}</p>
        ) : (
          <Select
            value={value.tag ?? ''}
            onValueChange={(tag) => onChange({ ...value, tag })}
            disabled={disabled}
          >
            <SelectTrigger className="w-full" aria-label={t('libraryChat.pickTag')}>
              <SelectValue placeholder={t('libraryChat.pickTag')} />
            </SelectTrigger>
            <SelectContent>
              {(tags ?? []).map((tag) => (
                <SelectItem key={tag.id} value={tag.name}>
                  {tag.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      )}

      {value.kind === 'collection' && (
        (collections ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('libraryChat.noCollections')}</p>
        ) : (
          <Select
            value={value.collection_id ?? ''}
            onValueChange={(collection_id) => onChange({ ...value, collection_id })}
            disabled={disabled}
          >
            <SelectTrigger className="w-full" aria-label={t('libraryChat.pickCollection')}>
              <SelectValue placeholder={t('libraryChat.pickCollection')} />
            </SelectTrigger>
            <SelectContent>
              {(collections ?? []).map((collection) => (
                <SelectItem key={collection.id} value={collection.id}>
                  {collection.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )
      )}
    </div>
  )
}
