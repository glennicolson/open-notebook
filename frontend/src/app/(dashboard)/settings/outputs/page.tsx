'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { OutputSettingsCard } from '@/components/settings/OutputSettingsCard'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Studio outputs. */
export default function OutputsPage() {
  const { t } = useTranslation()

  return (
    <SettingsPage title={t('outputs.settings.title')}>
      <OutputSettingsCard />
    </SettingsPage>
  )
}
