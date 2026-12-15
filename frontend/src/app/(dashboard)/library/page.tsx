'use client'

import { AppShell } from '@/components/layout/AppShell'
import { LibraryExportCard } from '@/components/clients/LibraryExportCard'
import { LibraryImportCard } from '@/components/clients/LibraryImportCard'
import { useTranslation } from '@/lib/hooks/use-translation'

export default function PromptLibraryPage() {
  const { t } = useTranslation()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <div className="space-y-1">
              <h1 className="font-display text-2xl font-bold tracking-tight">
                {t('clients.library.title')}
              </h1>
              <p className="text-sm text-muted-foreground">{t('clients.library.description')}</p>
            </div>
            <LibraryImportCard />
            <LibraryExportCard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
