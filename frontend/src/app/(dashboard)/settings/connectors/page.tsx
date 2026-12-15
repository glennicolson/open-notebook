'use client'

import { AppShell } from '@/components/layout/AppShell'
import { ConnectorsCard } from '@/components/connectors/ConnectorsCard'
import { ImageSourcesCard } from '@/components/connectors/ImageSourcesCard'
import { TakeoutImportCard } from '@/components/connectors/TakeoutImportCard'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Sources and connectors. */
export default function SourcesAndConnectorsPage() {
  const { t } = useTranslation()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <div className="space-y-1">
              <h1 className="font-display text-2xl font-bold tracking-tight">
                {t('sourcesBatch.pageTitle')}
              </h1>
              <p className="text-sm text-muted-foreground">{t('sourcesBatch.pageDesc')}</p>
            </div>
            <ConnectorsCard />
            <ImageSourcesCard />
            <TakeoutImportCard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
