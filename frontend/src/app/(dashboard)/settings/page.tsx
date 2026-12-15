'use client'

import { RefreshCw } from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import { CitationSettingsCard } from '@/components/citations/CitationSettingsCard'
import { Button } from '@/components/ui/button'
import { useSettings } from '@/lib/hooks/use-settings'
import { useTranslation } from '@/lib/hooks/use-translation'
import { SettingsForm } from './components/SettingsForm'

/**
 * Settings > Content Processing, the first settings page. Every other topic
 * has its own page: see `getSettingsNavigation`.
 */
export default function ContentSettingsPage() {
  const { t } = useTranslation()
  const { refetch } = useSettings()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-4 sm:p-6">
          <div className="max-w-4xl">
            <div className="flex items-center gap-4 mb-6">
              <h1 className="font-display text-2xl font-bold tracking-tight">{t('settings.contentProcessing')}</h1>
              <Button variant="outline" size="sm" aria-label={t('common.refresh')} title={t('common.refresh')} onClick={() => refetch()}>
                <RefreshCw className="h-4 w-4" />
              </Button>
            </div>
            <SettingsForm />
            <CitationSettingsCard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
