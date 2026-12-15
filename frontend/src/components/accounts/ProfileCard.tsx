'use client'

import { FormEvent, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { LoginAccountInfo } from '@/lib/api/accounts'
import { useProfileUpdate } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useRoleLabel } from './common'

/** Display name and email of the signed-in account. */
export function ProfileCard({ account }: { account: LoginAccountInfo }) {
  const { t } = useTranslation()
  const roleLabel = useRoleLabel()
  const save = useProfileUpdate()
  const [displayName, setDisplayName] = useState(account.display_name ?? '')
  const [email, setEmail] = useState(account.email ?? '')

  const submit = (event: FormEvent) => {
    event.preventDefault()
    save.mutate({ display_name: displayName.trim(), email: email.trim() || null })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {t('accounts.profileTitle')}
          {account.role && <Badge variant="secondary">{roleLabel(account.role)}</Badge>}
        </CardTitle>
        <CardDescription>{t('accounts.signedInAs', { username: account.username ?? '' })}</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="profile-name">{t('accounts.displayName')}</Label>
            <Input id="profile-name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} maxLength={200} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="profile-email">{t('accounts.email')}</Label>
            <Input id="profile-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} />
          </div>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={save.isPending}>
              {t('common.save')}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}
