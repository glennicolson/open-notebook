'use client'

import { FormEvent, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { AlertCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { consumeRedirectAfterLogin } from '@/lib/auth-redirect'
import { useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { SecondStepForm } from './SecondStepForm'

/**
 * Public page behind the link an admin hands out: the new account chooses its
 * password with the one-time setup code, and is signed in.
 */
export function SetupAccountForm() {
  const { t } = useTranslation()
  const router = useRouter()
  const params = useSearchParams()
  const { setupAccount, secondStep } = useAuthStore()
  const [username, setUsername] = useState(params.get('username') ?? '')
  const [code, setCode] = useState(params.get('code') ?? '')
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (secondStep) return <SecondStepForm />

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (password !== repeat) {
      setError(t('accounts.passwordsDiffer'))
      return
    }
    setBusy(true)
    setError(null)
    const result = await setupAccount(username.trim(), code.trim(), password)
    setBusy(false)
    if (!result.ok) {
      setError(
        result.status === 429
          ? t('authSession.tooManyAttempts', { seconds: result.retryAfterSeconds ?? 30 })
          : result.status === 401
            ? t('accounts.setupCodeWrong')
            : result.status === 0
              ? t('loginSettings.unreachable')
              : result.detail || t('loginSettings.failed')
      )
      return
    }
    if (result.outcome === 'signed-in') {
      router.replace(consumeRedirectAfterLogin())
    } else if (result.outcome === 'failed') {
      setError(t('loginSettings.failed'))
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <CardTitle role="heading" aria-level={1}>{t('accounts.setupTitle')}</CardTitle>
          <CardDescription>{t('accounts.setupDesc')}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="setup-username">{t('accounts.username')}</Label>
              <Input
                id="setup-username"
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={busy}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="setup-code">{t('accounts.setupCode')}</Label>
              <Input
                id="setup-code"
                name="setup-code"
                autoComplete="one-time-code"
                autoCapitalize="none"
                spellCheck={false}
                className="font-mono"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                disabled={busy}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="setup-password">{t('accounts.newPassword')}</Label>
              <Input
                id="setup-password"
                type="password"
                name="new-password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={busy}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="setup-repeat">{t('accounts.repeatPassword')}</Label>
              <Input
                id="setup-repeat"
                type="password"
                name="repeat-password"
                autoComplete="new-password"
                value={repeat}
                onChange={(e) => setRepeat(e.target.value)}
                disabled={busy}
              />
            </div>
            {error && (
              <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}
            <Button
              type="submit"
              className="w-full"
              disabled={busy || !username.trim() || !code.trim() || !password || !repeat}
            >
              {busy ? t('auth.signingIn') : t('accounts.setupSubmit')}
            </Button>
            <Link href="/login" className="block text-center text-xs text-muted-foreground underline underline-offset-2">
              {t('accounts.backToSignIn')}
            </Link>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
