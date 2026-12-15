'use client'

import { AppShell } from '@/components/layout/AppShell'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AccessKeysCard } from '@/components/accounts/AccessKeysCard'
import { ProfileCard } from '@/components/accounts/ProfileCard'
import { SessionsCard } from '@/components/accounts/SessionsCard'
import { TotpCard } from '@/components/accounts/TotpCard'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { LoginSettingsCard } from '../components/LoginSettingsCard'
import { PasskeysSettingsCard } from '../components/PasskeysSettingsCard'

/** Settings > Account: the signed-in account's profile, sign-in and keys. */
export default function AccountPage() {
  const { t } = useTranslation()
  const { account, multiUser, isAdmin } = useAccountRole()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('accounts.accountTitle')}</h1>
            {!account && <LoadingSpinner />}
            {account && multiUser && <ProfileCard key={account.user_id ?? ''} account={account} />}
            <LoginSettingsCard />
            <PasskeysSettingsCard />
            {account && multiUser && <TotpCard account={account} />}
            {account && account.source !== 'none' && <SessionsCard />}
            {account && multiUser && <AccessKeysCard account={account} isAdmin={isAdmin} />}
          </div>
        </div>
      </div>
    </AppShell>
  )
}
