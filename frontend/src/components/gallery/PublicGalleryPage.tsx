'use client'

import Link from 'next/link'
import { LayoutGrid, Pin } from 'lucide-react'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Badge } from '@/components/ui/badge'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { usePublicGallery } from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'

/**
 * The public gallery: notebooks their owners published, each opened through its
 * own read-only share link. Needs no account; shows "not available" while an
 * admin has the page off.
 */
export function PublicGalleryPage() {
  const { t } = useTranslation()
  const { data, isLoading, error } = usePublicGallery()

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <LoadingSpinner />
      </div>
    )
  }
  if (error || !data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-4">
        <Card className="w-full max-w-md text-center">
          <CardHeader>
            <LayoutGrid className="mx-auto h-8 w-8 text-muted-foreground" />
            <CardTitle>{t('collab.gallery.publicOffTitle')}</CardTitle>
            <CardDescription>{t('collab.gallery.publicOffDesc')}</CardDescription>
          </CardHeader>
        </Card>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-background">
      <main className="mx-auto max-w-4xl space-y-6 p-6">
        <header className="space-y-1 border-b pb-4">
          <Badge variant="secondary">{t('collab.gallery.publicBadge')}</Badge>
          <h1 className="font-display text-2xl font-bold tracking-tight">
            {data.title || t('collab.gallery.publicDefaultTitle')}
          </h1>
          <p className="text-sm text-muted-foreground">{t('collab.gallery.publicIntro')}</p>
        </header>
        {data.entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('collab.gallery.publicEmpty')}</p>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2">
            {data.entries.map((entry) => (
              <li key={entry.url_path}>
                <Link href={entry.url_path} className="block rounded-lg focus-visible:ring-2 focus-visible:ring-ring">
                  <Card className="card-hover h-full">
                    <CardHeader>
                      <CardTitle className="flex items-center gap-2 text-base">
                        {entry.pinned && (
                          <Pin className="h-3.5 w-3.5 text-fern" aria-label={t('collab.gallery.pinned')} />
                        )}
                        {entry.title}
                      </CardTitle>
                      {entry.summary && (
                        <CardDescription className="line-clamp-3">{entry.summary}</CardDescription>
                      )}
                    </CardHeader>
                  </Card>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  )
}
