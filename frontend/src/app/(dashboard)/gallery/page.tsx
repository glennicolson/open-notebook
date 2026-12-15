'use client'

import { AppShell } from '@/components/layout/AppShell'
import { GalleryView } from '@/components/gallery/GalleryView'
import { useTranslation } from '@/lib/hooks/use-translation'

export default function GalleryPage() {
  const { t } = useTranslation()
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="space-y-6 p-6">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('collab.gallery.title')}</h1>
            <p className="mt-1 max-w-3xl text-muted-foreground">{t('collab.gallery.description')}</p>
          </div>
          <GalleryView />
        </div>
      </div>
    </AppShell>
  )
}
