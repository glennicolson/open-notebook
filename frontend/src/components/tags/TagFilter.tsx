'use client'

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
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

/** Picks one tag to filter a list by. Hidden until at least one tag exists. */
export function TagFilter({ value, onChange, className, disabled = false }: TagFilterProps) {
  const { t } = useTranslation()
  const { data: tags } = useTags()

  if (!tags || tags.length === 0) return null

  return (
    <Select
      value={value ?? ALL}
      onValueChange={(next) => onChange(next === ALL ? null : next)}
      disabled={disabled}
    >
      <SelectTrigger className={cn('w-full sm:w-44', className)} aria-label={t('organization.filterByTag')}>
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
  )
}
