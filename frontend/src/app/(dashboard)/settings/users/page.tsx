'use client'

import { AppShell } from '@/components/layout/AppShell'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AuditLog } from '@/components/accounts/AuditLog'
import { SsoSettings } from '@/components/accounts/SsoSettings'
import { UsersAdmin } from '@/components/accounts/UsersAdmin'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Users: accounts, the audit log and single sign-on, for admins. */
export default function UsersPage() {
  const { t } = useTranslation()
  const { account, isAdmin } = useAccountRole()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-5xl space-y-6">
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('accounts.usersTitle')}</h1>
            {!account && <LoadingSpinner />}
            {account && !isAdmin && <p className="text-sm text-muted-foreground">{t('accounts.adminsOnly')}</p>}
            {isAdmin && (
              <Tabs defaultValue="users">
                <TabsList>
                  <TabsTrigger value="users">{t('accounts.usersTab')}</TabsTrigger>
                  <TabsTrigger value="audit">{t('accounts.auditTab')}</TabsTrigger>
                  <TabsTrigger value="sso">{t('accounts.ssoTab')}</TabsTrigger>
                </TabsList>
                <TabsContent value="users" className="pt-4">
                  <UsersAdmin currentUserId={account?.user_id} />
                </TabsContent>
                <TabsContent value="audit" className="pt-4">
                  <AuditLog />
                </TabsContent>
                <TabsContent value="sso" className="pt-4">
                  <SsoSettings />
                </TabsContent>
              </Tabs>
            )}
          </div>
        </div>
      </div>
    </AppShell>
  )
}
