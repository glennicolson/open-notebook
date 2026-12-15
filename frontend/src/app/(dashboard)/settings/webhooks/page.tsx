'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { WebhooksSettingsCard } from '@/components/settings/WebhooksSettingsCard'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Webhooks. */
export default function WebhooksPage() {
  const { t } = useTranslation()
  // Instance-wide, for admins; the API refuses others too (ADR-029).
  const { canManageInstance } = useAccountRole()

  return (
    <SettingsPage title={t('agents.webhooksTitle')}>
      {canManageInstance && <WebhooksSettingsCard />}
    </SettingsPage>
  )
}
