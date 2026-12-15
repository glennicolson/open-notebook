'use client'

import { AppShell } from '@/components/layout/AppShell'
import { SettingsForm } from './components/SettingsForm'
import { DiscoverySettingsCard } from '@/components/settings/DiscoverySettingsCard'
import { WebSearchSettingsCard } from '@/components/settings/WebSearchSettingsCard'
import { AgentToolsSettingsCard } from '@/components/settings/AgentToolsSettingsCard'
import { McpServersCard } from '@/components/settings/McpServersCard'
import { IntegrationsSettingsCard } from '@/components/settings/IntegrationsSettingsCard'
import { WebhooksSettingsCard } from '@/components/settings/WebhooksSettingsCard'
import { BackupRestoreCard } from './components/BackupRestoreCard'
import { LoginSettingsCard } from './components/LoginSettingsCard'
import { PasskeysSettingsCard } from './components/PasskeysSettingsCard'
import { useSettings } from '@/lib/hooks/use-settings'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { Button } from '@/components/ui/button'
import { RefreshCw } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import { CitationSettingsCard } from '@/components/citations/CitationSettingsCard'
import { OutputSettingsCard } from '@/components/settings/OutputSettingsCard'
import { VoiceSettingsCard } from '@/components/voice/VoiceSettingsCard'

export default function SettingsPage() {
  const { t } = useTranslation()
  const { refetch } = useSettings()
  // Instance-wide integrations are admin-only (ADR-029); the API refuses them too.
  const { canManageInstance } = useAccountRole()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-4 sm:p-6">
          <div className="max-w-4xl">
            <div className="flex items-center gap-4 mb-6">
              <h1 className="font-display text-2xl font-bold tracking-tight">{t('navigation.settings')}</h1>
              <Button variant="outline" size="sm" onClick={() => refetch()}>
                <RefreshCw className="h-4 w-4" />
              </Button>
            </div>

            <div className="mb-6"><LoginSettingsCard /></div>
            <div className="mb-6"><PasskeysSettingsCard /></div>
            <SettingsForm />
            <DiscoverySettingsCard />
            <WebSearchSettingsCard />
            <AgentToolsSettingsCard />
            {canManageInstance && <McpServersCard />}
            {canManageInstance && <IntegrationsSettingsCard />}
            {canManageInstance && <WebhooksSettingsCard />}
            <CitationSettingsCard />
            <OutputSettingsCard />
            <VoiceSettingsCard />
            <div className="mt-6"><BackupRestoreCard /></div>
          </div>
        </div>
      </div>
    </AppShell>
  )
}
