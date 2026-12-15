'use client'

import { InstanceActivity } from '@/components/collab/analytics/InstanceActivity'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AppShell } from '@/components/layout/AppShell'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Activity: how the instance is used, for admins. */
export default function ActivityPage() {
  const { t } = useTranslation()
  const { account, multiUser, canManageInstance } = useAccountRole()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-5xl space-y-6">
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('collab.analytics.adminTitle')}</h1>
            {multiUser && !account ? <LoadingSpinner /> : null}
            {!canManageInstance ? (
              <p className="text-sm text-muted-foreground">{t('collab.analytics.adminsOnly')}</p>
            ) : (
              <InstanceActivity />
            )}
          </div>
        </div>
      </div>
    </AppShell>
  )
}
