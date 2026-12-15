'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { DiscoverySettingsCard } from '@/components/settings/DiscoverySettingsCard'
import { WebSearchSettingsCard } from '@/components/settings/WebSearchSettingsCard'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Web search: the services chat, agents and source discovery search with. */
export default function WebSearchPage() {
  const { t } = useTranslation()

  return (
    <SettingsPage title={t('agents.webSearchTitle')}>
      <WebSearchSettingsCard />
      <DiscoverySettingsCard />
    </SettingsPage>
  )
}
