'use client'

import { Copy, Globe, Lock } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useCopyItem, useSetItemVisibility } from '@/lib/hooks/use-shared-library'
import { useTranslation } from '@/lib/hooks/use-translation'
import { type LibraryKind, type LibrarySharing, sharingOf } from '@/lib/types/shared-library'
import { cn } from '@/lib/utils'

/** Who an item is for, in words: yours, someone's, or the instance's. */
export function SharingBadge({ sharing, className }: { sharing: LibrarySharing | null; className?: string }) {
  const { t } = useTranslation()
  if (!sharing) return null
  let label: string
  if (sharing.is_mine) {
    label =
      sharing.visibility === 'private'
        ? t('collab.sharedLibrary.onlyYou')
        : t('collab.sharedLibrary.sharedByYou')
  } else if (sharing.owner_name) {
    label = t('collab.sharedLibrary.sharedBy', { name: sharing.owner_name })
  } else if (sharing.visibility === 'private') {
    label = t('collab.sharedLibrary.privateToOwner')
  } else {
    label = t('collab.sharedLibrary.sharedWithEveryone')
  }
  const Icon = sharing.visibility === 'private' ? Lock : Globe
  return (
    <Badge variant="secondary" className={cn('gap-1', className)} data-testid="sharing-badge">
      <Icon className="size-3" aria-hidden />
      {label}
    </Badge>
  )
}

interface SharingControlsProps {
  kind: LibraryKind
  /** The item as the API returned it (agent, transformation, artifact type, profile). */
  item: { id: string; sharing?: LibrarySharing | null }
  /** The item's name, for screen readers. */
  name: string
  className?: string
}

/**
 * The badge, the publish toggle (owners; admins may unpublish) and the Copy
 * action (people who may create items, on items that are not theirs).
 */
export function SharingControls(props: SharingControlsProps) {
  const sharing = sharingOf(props.item)
  // Items from an API without sharing (older servers, tests) show nothing.
  if (!sharing) return null
  return <SharingActions {...props} sharing={sharing} />
}

function SharingActions({
  kind,
  item,
  name,
  className,
  sharing,
}: SharingControlsProps & { sharing: LibrarySharing }) {
  const { t } = useTranslation()
  const { canWrite } = useAccountRole()
  const setVisibility = useSetItemVisibility(kind)
  const copy = useCopyItem(kind)

  const published = sharing.visibility === 'instance'
  return (
    <div className={cn('flex flex-wrap items-center gap-2', className)}>
      <SharingBadge sharing={sharing} />
      {sharing.can_publish && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-pressed={published}
          aria-label={
            published
              ? t('collab.sharedLibrary.unpublishNamed', { name })
              : t('collab.sharedLibrary.publishNamed', { name })
          }
          disabled={setVisibility.isPending}
          onClick={() =>
            setVisibility.mutate({ id: item.id, visibility: published ? 'private' : 'instance' })
          }
        >
          {published ? <Lock className="mr-2 size-4" /> : <Globe className="mr-2 size-4" />}
          {published ? t('collab.sharedLibrary.unpublish') : t('collab.sharedLibrary.publish')}
        </Button>
      )}
      {!sharing.is_mine && canWrite && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-label={t('collab.sharedLibrary.copyNamed', { name })}
          disabled={copy.isPending}
          onClick={() => copy.mutate(item.id)}
        >
          <Copy className="mr-2 size-4" />
          {t('collab.sharedLibrary.copy')}
        </Button>
      )}
    </div>
  )
}
