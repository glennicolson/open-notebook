'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { Monitor } from 'lucide-react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { useRevokeSession, useSessions } from '@/lib/hooks/use-accounts'
import { useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useWhen } from './common'

/** Where this account is signed in; any of them can be ended from here. */
export function SessionsCard() {
  const { t } = useTranslation()
  const when = useWhen()
  const router = useRouter()
  const { data: sessions, isLoading } = useSessions()
  const revoke = useRevokeSession()
  const signOutEverywhere = useAuthStore((state) => state.signOutEverywhere)
  const [confirmAll, setConfirmAll] = useState(false)
  const [busy, setBusy] = useState(false)

  const endAll = async () => {
    setBusy(true)
    const ok = await signOutEverywhere()
    setBusy(false)
    setConfirmAll(false)
    if (ok) router.push('/login')
    else toast.error(t('loginSettings.failed'))
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Monitor className="h-5 w-5" />
          {t('accounts.sessionsTitle')}
        </CardTitle>
        <CardDescription>{t('accounts.sessionsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading && <LoadingSpinner />}
        <ul className="space-y-2">
          {(sessions ?? []).map((session) => (
            <li key={session.id} className="flex items-center gap-3 rounded-md border p-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <span className="truncate">{session.client || t('accounts.unknownClient')}</span>
                  {session.current && <Badge>{t('accounts.thisBrowser')}</Badge>}
                  <Badge variant="outline">{session.method}</Badge>
                </div>
                <div className="text-xs text-muted-foreground">
                  {t('accounts.sessionDates', {
                    created: when(session.created),
                    used: when(session.last_used),
                    expires: when(session.expires_at),
                  })}
                </div>
              </div>
              {!session.current && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={revoke.isPending}
                  onClick={() => revoke.mutate(session.id)}
                >
                  {t('accounts.signOutSession')}
                </Button>
              )}
            </li>
          ))}
        </ul>
        <Button variant="outline" onClick={() => setConfirmAll(true)}>
          {t('accounts.signOutEverywhere')}
        </Button>
      </CardContent>
      <ConfirmDialog
        open={confirmAll}
        onOpenChange={setConfirmAll}
        title={t('accounts.signOutEverywhere')}
        description={t('accounts.signOutEverywhereDesc')}
        confirmText={t('accounts.signOutEverywhere')}
        isLoading={busy}
        onConfirm={() => void endAll()}
      />
    </Card>
  )
}
