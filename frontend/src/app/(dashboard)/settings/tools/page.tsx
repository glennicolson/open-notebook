'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { AgentToolsSettingsCard } from '@/components/settings/AgentToolsSettingsCard'
import { McpServersCard } from '@/components/settings/McpServersCard'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Agent tools: what agents may do, and the MCP servers that add tools. */
export default function AgentToolsPage() {
  const { t } = useTranslation()
  // Instance-wide, for admins; the API refuses others too (ADR-029).
  const { canManageInstance } = useAccountRole()

  return (
    <SettingsPage title={t('agents.toolsTitle')}>
      <AgentToolsSettingsCard />
      {canManageInstance && <McpServersCard />}
    </SettingsPage>
  )
}
