'use client'

import { FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { AlertCircle, KeyRound } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { consumeRedirectAfterLogin } from '@/lib/auth-redirect'
import { LoginChangeResult, useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getPasskey, PasskeyError, passkeysSupported } from '@/lib/webauthn'

/**
 * The step after a right password when the login has passkeys: the passkey
 * itself, or one of the recovery codes (ADR-026).
 */
export function SecondStepForm() {
  const { t } = useTranslation()
  const router = useRouter()
  const { secondStep, finishWithPasskey, finishWithRecoveryCode, finishWithTotp, cancelSecondStep } = useAuthStore()

  const supported = passkeysSupported()
  const passkeyOptions = secondStep?.passkeyOptions ?? null
  const canUsePasskey = supported && passkeyOptions !== null
  const canUseTotp = secondStep?.totp === true

  const [mode, setMode] = useState<'passkey' | 'totp' | 'recovery'>(
    canUsePasskey ? 'passkey' : canUseTotp ? 'totp' : 'recovery'
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [code, setCode] = useState('')
  const startedFor = useRef<string | null>(null)
  const prompt = useRef<AbortController | null>(null)

  /** A refusal that ends this step: back to the password, with the reason. */
  const endStep = useCallback(
    (result: LoginChangeResult, fallback: string) => {
      if (result.status === 429) {
        cancelSecondStep(t('authSession.tooManyAttempts', { seconds: result.retryAfterSeconds ?? 30 }))
      } else if (result.status === 0) {
        cancelSecondStep(t('loginSettings.unreachable'))
      } else {
        cancelSecondStep(fallback)
      }
    },
    [cancelSecondStep, t]
  )

  const expired = useCallback(() => {
    if (secondStep && Date.now() >= secondStep.expiresAt) {
      cancelSecondStep(t('passkeys.expired'))
      return true
    }
    return false
  }, [secondStep, cancelSecondStep, t])

  const askPasskey = useCallback(async () => {
    if (!passkeyOptions || expired()) return
    setBusy(true)
    setError(null)
    const controller = new AbortController()
    prompt.current = controller
    try {
      const credential = await getPasskey(passkeyOptions, controller.signal)
      const result = await finishWithPasskey(credential)
      if (result.ok) {
        router.push(consumeRedirectAfterLogin())
        return
      }
      // The server takes one answer per password: whatever went wrong, the
      // next try starts from the password.
      endStep(result, t('passkeys.refused'))
    } catch (err) {
      // Closed on purpose (the recovery code was chosen): nothing to report.
      if (controller.signal.aborted) return
      const kind = err instanceof PasskeyError ? err.kind : 'failed'
      setError(kind === 'unsupported' ? t('passkeys.unsupported') : t('passkeys.cancelled'))
    } finally {
      if (prompt.current === controller) {
        prompt.current = null
        setBusy(false)
      }
    }
  }, [passkeyOptions, expired, finishWithPasskey, router, endStep, t])

  // Ask for the passkey straight away, once per sign-in attempt. A browser
  // that wants a click first refuses, and the button below is that click.
  useEffect(() => {
    if (!secondStep || !canUsePasskey || mode !== 'passkey' || startedFor.current === secondStep.token) return
    startedFor.current = secondStep.token
    void askPasskey()
  }, [secondStep, canUsePasskey, mode, askPasskey])

  if (!secondStep) return null

  const submitCode = async (event: FormEvent) => {
    event.preventDefault()
    if (!code.trim() || expired()) return
    setBusy(true)
    setError(null)
    const result =
      mode === 'totp' ? await finishWithTotp(code.trim()) : await finishWithRecoveryCode(code.trim())
    setBusy(false)
    if (result.ok) {
      router.push(consumeRedirectAfterLogin())
      return
    }
    if (result.status === 401 && !expired()) {
      // A typo: the same step can be tried again.
      setError(mode === 'totp' ? t('accounts.totpCodeWrong') : t('passkeys.codeWrong'))
      return
    }
    if (result.status === 401) return
    endStep(result, result.detail || t('loginSettings.failed'))
  }

  const switchTo = (next: 'totp' | 'recovery') => {
    // A prompt that is still open (a security key waiting to be touched)
    // must not block the way to the code.
    prompt.current?.abort()
    prompt.current = null
    setBusy(false)
    setError(null)
    setCode('')
    setMode(next)
  }

  const notice = canUseTotp && !canUsePasskey
    ? null
    : !supported
    ? t('passkeys.unsupported')
    : passkeyOptions === null
      ? t('passkeys.notHere', { origins: secondStep.passkeyOrigins.join(', ') })
      : null

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <CardTitle role="heading" aria-level={1}>{t('passkeys.secondStepTitle')}</CardTitle>
          <CardDescription>
            {mode === 'totp' ? t('accounts.totpStepDesc') : t('passkeys.secondStepDesc')}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="space-y-4">
            {notice && (
              <div className="rounded-md border border-warn/30 bg-warn-tint p-3 text-sm">{notice}</div>
            )}

            {mode === 'passkey' && canUsePasskey && (
              <Button type="button" className="w-full" onClick={() => void askPasskey()} disabled={busy}>
                <KeyRound className="mr-2 h-4 w-4" />
                {busy ? t('passkeys.waiting') : t('passkeys.usePasskey')}
              </Button>
            )}

            {(mode === 'recovery' || mode === 'totp') && (
              <form onSubmit={submitCode} className="space-y-3">
                <Input
                  key={mode}
                  name={mode === 'totp' ? 'totp-code' : 'recovery-code'}
                  autoComplete="one-time-code"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  inputMode={mode === 'totp' ? 'numeric' : undefined}
                  autoFocus
                  aria-label={mode === 'totp' ? t('accounts.totpCodeLabel') : t('passkeys.recoveryCodeLabel')}
                  placeholder={mode === 'totp' ? '123456' : 'xxxx-xxxx-xxxx-xxxx'}
                  className="font-mono"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  disabled={busy}
                />
                <p className="text-xs text-muted-foreground">
                  {mode === 'totp' ? t('accounts.totpCodeHelp') : t('passkeys.recoveryCodeHelp')}
                </p>
                <Button type="submit" className="w-full" disabled={busy || !code.trim()}>
                  {busy ? t('auth.signingIn') : t('passkeys.signInWithCode')}
                </Button>
              </form>
            )}

            {error && (
              <div role="alert" className="flex items-start gap-2 text-destructive text-sm">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex flex-col items-center gap-1 border-t pt-3">
              {mode !== 'passkey' && canUsePasskey && (
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  onClick={() => {
                    setError(null)
                    setCode('')
                    setMode('passkey')
                  }}
                  disabled={busy}
                >
                  {t('passkeys.backToPasskey')}
                </Button>
              )}
              {mode !== 'totp' && canUseTotp && (
                <Button type="button" variant="link" size="sm" onClick={() => switchTo('totp')}>
                  {t('accounts.useTotpCode')}
                </Button>
              )}
              {mode !== 'recovery' && (
                <Button type="button" variant="link" size="sm" onClick={() => switchTo('recovery')}>
                  {t('passkeys.useRecoveryCode')}
                </Button>
              )}
              <Button
                type="button"
                variant="link"
                size="sm"
                onClick={() => {
                  prompt.current?.abort()
                  cancelSecondStep()
                }}
              >
                {t('passkeys.startOver')}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
