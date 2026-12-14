'use client'

import { FormEvent, useId, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useRouter } from 'next/navigation'
import { AlertCircle, ShieldAlert, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoginAccount } from '@/lib/api/auth-account'
import { LOGIN_ACCOUNT_KEY, useLoginAccount } from '@/lib/hooks/use-login-account'
import { LoginChangeResult, useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'

type Translate = ReturnType<typeof useTranslation>['t']

/** What to tell the user when the server refused; `wrongSecret` names the 401 case. */
function refusalMessage(result: LoginChangeResult, wrongSecret: string, t: Translate): string {
  if (result.status === 429) {
    return t('authSession.tooManyAttempts', { seconds: result.retryAfterSeconds ?? 30 })
  }
  if (result.status === 401) return wrongSecret
  if (result.status === 0) return t('loginSettings.unreachable')
  // 400 and 409 carry the server's own sentence (which rule was broken).
  return result.detail || t('loginSettings.failed')
}

function FormError({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{message}</span>
    </div>
  )
}

function CreateLoginForm({ account, onDone }: { account: LoginAccount; onDone: () => void }) {
  const { t } = useTranslation()
  const id = useId()
  const setupLogin = useAuthStore((state) => state.setupLogin)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [setupCode, setSetupCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (password.length < account.password_min_length) {
      setError(t('loginSettings.passwordTooShort', { count: account.password_min_length }))
      return
    }
    if (password !== confirm) {
      setError(t('loginSettings.passwordsDiffer'))
      return
    }
    setSaving(true)
    setError(null)
    const result = await setupLogin(username.trim(), password, setupCode.trim())
    setSaving(false)
    if (!result.ok) {
      setError(refusalMessage(result, t('loginSettings.setupCodeWrong'), t))
      return
    }
    setPassword('')
    setConfirm('')
    setSetupCode('')
    toast.success(t('loginSettings.created'))
    onDone()
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn-tint p-3 text-sm">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
        <span>{t('loginSettings.noLogin')}</span>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor={`${id}-username`}>{t('loginSettings.username')}</Label>
          <Input
            id={`${id}-username`}
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={64}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            disabled={saving}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-password`}>{t('loginSettings.password')}</Label>
          <Input
            id={`${id}-password`}
            name="new-password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={saving}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-confirm`}>{t('loginSettings.confirmPassword')}</Label>
          <Input
            id={`${id}-confirm`}
            name="confirm-password"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            disabled={saving}
          />
        </div>
        <p className="text-xs text-muted-foreground sm:col-span-2">
          {t('loginSettings.passwordHint', { count: account.password_min_length })}
        </p>
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor={`${id}-code`}>{t('loginSettings.setupCode')}</Label>
          <Input
            id={`${id}-code`}
            name="setup-code"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            value={setupCode}
            onChange={(e) => setSetupCode(e.target.value)}
            disabled={saving}
          />
          <p className="text-xs text-muted-foreground">{t('loginSettings.setupCodeHelp')}</p>
          {account.setup_code_path && (
            <code className="block break-all rounded bg-muted px-2 py-1 text-xs">
              {account.setup_code_path}
            </code>
          )}
        </div>
      </div>
      <FormError message={error} />
      <Button
        type="submit"
        disabled={saving || !username.trim() || !password || !confirm || !setupCode.trim()}
      >
        {saving ? <LoadingSpinner size="sm" /> : t('loginSettings.create')}
      </Button>
    </form>
  )
}

function ChangeLoginForm({ account, onDone }: { account: LoginAccount; onDone: () => void }) {
  const { t } = useTranslation()
  const id = useId()
  const changeLogin = useAuthStore((state) => state.changeLogin)
  const currentUsername = account.username ?? ''
  const [username, setUsername] = useState(currentUsername)
  const [currentPassword, setCurrentPassword] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const usernameChanged = username.trim() !== '' && username.trim() !== currentUsername
  const somethingToSave = usernameChanged || password !== ''

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (password && password.length < account.password_min_length) {
      setError(t('loginSettings.passwordTooShort', { count: account.password_min_length }))
      return
    }
    if (password !== confirm) {
      setError(t('loginSettings.passwordsDiffer'))
      return
    }
    setSaving(true)
    setError(null)
    const result = await changeLogin(currentPassword, {
      newUsername: usernameChanged ? username.trim() : undefined,
      newPassword: password || undefined,
    })
    setSaving(false)
    if (!result.ok) {
      setError(refusalMessage(result, t('loginSettings.currentPasswordWrong'), t))
      return
    }
    setCurrentPassword('')
    setPassword('')
    setConfirm('')
    toast.success(t('loginSettings.changed'))
    onDone()
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="flex items-start gap-2 rounded-md border border-fern/30 bg-fern-tint p-3 text-sm">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-fern" />
        <span>{t('loginSettings.protected', { username: currentUsername })}</span>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${id}-username`}>{t('loginSettings.username')}</Label>
          <Input
            id={`${id}-username`}
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={64}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            disabled={saving}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-current`}>{t('loginSettings.currentPassword')}</Label>
          <Input
            id={`${id}-current`}
            name="current-password"
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            disabled={saving}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-password`}>{t('loginSettings.newPassword')}</Label>
          <Input
            id={`${id}-password`}
            name="new-password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={saving}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${id}-confirm`}>{t('loginSettings.confirmPassword')}</Label>
          <Input
            id={`${id}-confirm`}
            name="confirm-password"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            disabled={saving}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">{t('loginSettings.changeHint')}</p>
      <FormError message={error} />
      <Button type="submit" disabled={saving || !currentPassword || !somethingToSave}>
        {saving ? <LoadingSpinner size="sm" /> : t('loginSettings.save')}
      </Button>
    </form>
  )
}

/**
 * Ends every session, this browser's included: for a device that was lost or
 * left signed in somewhere. Signing in again needs the password.
 */
function SignOutEverywhere() {
  const { t } = useTranslation()
  const router = useRouter()
  const signOutEverywhere = useAuthStore((state) => state.signOutEverywhere)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)

  const confirm = async () => {
    setBusy(true)
    const ok = await signOutEverywhere()
    setBusy(false)
    setConfirming(false)
    if (ok) {
      router.push('/login')
    } else {
      toast.error(t('loginSettings.signOutEverywhereFailed'))
    }
  }

  return (
    <div className="mt-6 space-y-2 border-t pt-4">
      <p className="text-sm text-muted-foreground">{t('loginSettings.signOutEverywhereHint')}</p>
      <Button variant="outline" onClick={() => setConfirming(true)} disabled={busy}>
        {t('loginSettings.signOutEverywhere')}
      </Button>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t('loginSettings.signOutEverywhere')}
        description={t('loginSettings.signOutEverywhereConfirm')}
        confirmText={t('loginSettings.signOutEverywhere')}
        onConfirm={confirm}
        isLoading={busy}
      />
    </div>
  )
}

/**
 * The instance's single login: create it, or change its username or password.
 * The server keeps only a hash of the password (ADR-025).
 */
export function LoginSettingsCard() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: account, isLoading, isError } = useLoginAccount()

  const refresh = () => queryClient.invalidateQueries({ queryKey: LOGIN_ACCOUNT_KEY })

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('loginSettings.title')}</CardTitle>
        <CardDescription>{t('loginSettings.description')}</CardDescription>
      </CardHeader>
      <CardContent>
        {isLoading && <LoadingSpinner />}
        {isError && <FormError message={t('loginSettings.loadFailed')} />}
        {account?.source === 'none' && <CreateLoginForm account={account} onDone={refresh} />}
        {account?.source === 'database' && (
          // Remount after a change so the form starts from the saved username.
          <ChangeLoginForm key={account.username ?? ''} account={account} onDone={refresh} />
        )}
        {account?.source === 'environment' && (
          <div className="flex items-start gap-2 rounded-md border p-3 text-sm">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <span>{t('loginSettings.fromConfiguration')}</span>
          </div>
        )}
        {(account?.source === 'database' || account?.source === 'environment') && (
          <SignOutEverywhere />
        )}
      </CardContent>
    </Card>
  )
}
