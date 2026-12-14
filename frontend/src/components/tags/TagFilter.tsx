'use client'

import { useEffect, useState } from 'react'
import { Settings2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ManageTagsDialog } from '@/components/tags/ManageTagsDialog'
import { useTags } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

// Radix Select has no empty value; this stands for "no filter".
const ALL = '__all__'

interface TagFilterProps {
  value: string | null
  onChange: (tag: string | null) => void
  className?: string
  disabled?: boolean
}

/**
 * Picks one tag to filter a list by, next to a button that opens the dialog
 * to rename or delete tags. Hidden until at least one tag exists.
 */
export function TagFilter({ value, onChange, className, disabled = false }: TagFilterProps) {
  const { t } = useTranslation()
  const { data: tags } = useTags()
  const [manageOpen, setManageOpen] = useState(false)

  // A tag renamed or deleted while selected no longer filters anything.
  const selectedIsGone =
    value !== null && tags !== undefined && !tags.some((tag) => tag.name === value)
  useEffect(() => {
    if (selectedIsGone) onChange(null)
  }, [selectedIsGone, onChange])

  if (!tags || tags.length === 0) {
    // Deleting the last tag hides the filter, not the dialog it was deleted in.
    return manageOpen ? <ManageTagsDialog open onOpenChange={setManageOpen} /> : null
  }

  return (
    <div className={cn('flex w-full items-center gap-2 sm:w-auto', className)}>
      <Select
        value={selectedIsGone ? ALL : (value ?? ALL)}
        onValueChange={(next) => onChange(next === ALL ? null : next)}
        disabled={disabled}
      >
        <SelectTrigger
          className="min-w-0 flex-1 sm:w-44 sm:flex-none"
          aria-label={t('organization.filterByTag')}
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>{t('organization.allTags')}</SelectItem>
          {tags.map((tag) => (
            <SelectItem key={tag.id} value={tag.name}>
              {tag.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="shrink-0"
        onClick={() => setManageOpen(true)}
        aria-label={t('organization.manageTags')}
        title={t('organization.manageTags')}
      >
        <Settings2 className="h-4 w-4" aria-hidden />
      </Button>
      <ManageTagsDialog open={manageOpen} onOpenChange={setManageOpen} />
    </div>
  )
}
