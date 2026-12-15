'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { IntegrationsSettingsCard } from '@/components/settings/IntegrationsSettingsCard'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Email and calendar. */
export default function EmailAndCalendarPage() {
  const { t } = useTranslation()
  // Instance-wide, for admins; the API refuses others too (ADR-029).
  const { canManageInstance } = useAccountRole()

  return (
    <SettingsPage title={t('agents.integrationsTitle')}>
      {canManageInstance && <IntegrationsSettingsCard />}
    </SettingsPage>
  )
}
