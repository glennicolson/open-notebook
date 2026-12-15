'use client'

import { useState } from 'react'
import Link from 'next/link'
import { Copy, ExternalLink, FileText, Pin, Star, StickyNote } from 'lucide-react'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useGallery } from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { FeaturedNotebook } from '@/lib/types/gallery'
import { AdminGalleryPanel } from './AdminGalleryPanel'
import { DuplicateNotebookDialog } from './DuplicateNotebookDialog'

function FeaturedCard({
  notebook,
  canCopy,
  onCopy,
}: {
  notebook: FeaturedNotebook
  canCopy: boolean
  onCopy: (notebook: FeaturedNotebook) => void
}) {
  const { t } = useTranslation()
  const href = `/notebooks/${encodeURIComponent(notebook.notebook_id)}`
  return (
    <Card className="flex h-full flex-col">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">
          <Link href={href} className="rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring">
            {notebook.name}
          </Link>
        </CardTitle>
        {notebook.owner_name && (
          <CardDescription>{t('collab.gallery.byOwner', { name: notebook.owner_name })}</CardDescription>
        )}
      </CardHeader>
      <CardContent className="mt-auto space-y-3">
        {notebook.description && (
          <p className="line-clamp-2 text-sm text-muted-foreground">{notebook.description}</p>
        )}
        <div className="flex items-center gap-3 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <FileText className="h-3 w-3" aria-hidden />
            {t('collab.gallery.sourceCount', { count: notebook.source_count })}
          </span>
          <span className="flex items-center gap-1">
            <StickyNote className="h-3 w-3" aria-hidden />
            {t('collab.gallery.noteCount', { count: notebook.note_count })}
          </span>
        </div>
        <div className="flex gap-2">
          <Button asChild variant="outline" size="sm">
            <Link href={href}>{t('collab.gallery.open')}</Link>
          </Button>
          <Button
            size="sm"
            onClick={() => onCopy(notebook)}
            disabled={!canCopy}
            title={canCopy ? undefined : t('collab.gallery.viewerCannotCopy')}
          >
            <Copy className="mr-1 h-4 w-4" />
            {t('collab.gallery.copyToMine')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

/** The in-app gallery: featured notebooks, published ones, and (admins) curation. */
export function GalleryView() {
  const { t } = useTranslation()
  const { data, isLoading } = useGallery()
  const [copying, setCopying] = useState<FeaturedNotebook | null>(null)

  if (isLoading || !data) {
    return (
      <div className="flex justify-center py-12">
        <LoadingSpinner />
      </div>
    )
  }

  return (
    <div className="space-y-8">
      <section className="space-y-3" aria-labelledby="gallery-featured">
        <div>
          <h2 id="gallery-featured" className="flex items-center gap-2 text-lg font-semibold">
            <Star className="h-4 w-4 text-gold" aria-hidden />
            {t('collab.gallery.featuredHeading')}
          </h2>
          <p className="text-sm text-muted-foreground">{t('collab.gallery.featuredIntro')}</p>
        </div>
        {!data.can_copy && (
          <p className="rounded-md bg-warn-tint p-3 text-sm">{t('collab.gallery.viewerCannotCopy')}</p>
        )}
        {data.featured.length === 0 ? (
          <EmptyState
            icon={Star}
            title={t('collab.gallery.noFeatured')}
            description={t('collab.gallery.noFeaturedHint')}
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {data.featured.map((notebook) => (
              <FeaturedCard
                key={notebook.notebook_id}
                notebook={notebook}
                canCopy={data.can_copy}
                onCopy={setCopying}
              />
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3" aria-labelledby="gallery-published">
        <div>
          <h2 id="gallery-published" className="text-lg font-semibold">
            {t('collab.gallery.publishedHeading')}
          </h2>
          <p className="text-sm text-muted-foreground">
            {data.public_enabled
              ? t('collab.gallery.publishedIntroOn')
              : t('collab.gallery.publishedIntroOff')}
          </p>
        </div>
        {data.entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('collab.gallery.noEntries')}</p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {data.entries.map((entry) => (
              <li key={entry.id}>
                <Card className="h-full">
                  <CardHeader className="pb-2">
                    <CardTitle className="flex items-center gap-2 text-base">
                      {entry.pinned && <Pin className="h-3.5 w-3.5 text-fern" aria-label={t('collab.gallery.pinned')} />}
                      {entry.title}
                      {entry.hidden && <Badge variant="outline">{t('collab.gallery.hidden')}</Badge>}
                    </CardTitle>
                    {entry.summary && <CardDescription className="line-clamp-2">{entry.summary}</CardDescription>}
                  </CardHeader>
                  <CardContent>
                    {entry.url_path && entry.link_alive ? (
                      <a
                        href={entry.url_path}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-sm underline underline-offset-2"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        {t('collab.gallery.openReadOnly')}
                      </a>
                    ) : (
                      <span className="text-sm text-muted-foreground">{t('collab.gallery.linkGone')}</span>
                    )}
                  </CardContent>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </section>

      {data.is_admin && <AdminGalleryPanel />}

      {copying && (
        <DuplicateNotebookDialog
          open
          onOpenChange={(open) => !open && setCopying(null)}
          notebookId={copying.notebook_id}
          notebookName={copying.name}
          fromGallery
        />
      )}
    </div>
  )
}
