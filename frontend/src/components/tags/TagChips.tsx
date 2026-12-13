'use client'

import { Tag as TagIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { useItemTags } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { TaggableType } from '@/lib/types/organization'

interface TagChipsProps {
  tags: string[]
  className?: string
}

/** Read-only tag chips. Renders nothing for an untagged item. */
export function TagChips({ tags, className }: TagChipsProps) {
  const { t } = useTranslation()
  if (tags.length === 0) return null

  return (
    <ul className={cn('flex flex-wrap items-center gap-1', className)} aria-label={t('organization.tags')}>
      {tags.map((tag) => (
        <li key={tag} className="flex min-w-0">
          <Badge variant="outline" className="max-w-full font-normal text-muted-foreground">
            <TagIcon aria-hidden />
            <span className="truncate">{tag}</span>
          </Badge>
        </li>
      ))}
    </ul>
  )
}

interface ItemTagChipsProps {
  itemId: string
  type: TaggableType
  className?: string
}

/** Chips for one notebook, source or note, read from the shared assignments map. */
export function ItemTagChips({ itemId, type, className }: ItemTagChipsProps) {
  const tags = useItemTags(itemId, type)
  return <TagChips tags={tags} className={className} />
}
