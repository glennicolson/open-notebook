'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { AlertCircle } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { consumeRedirectAfterLogin } from '@/lib/auth-redirect'
import { useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { SecondStepForm } from './SecondStepForm'

/**
 * Where the provider sends the browser back after single sign-on: trades the
 * one-time code for a session, then goes on like a sign-in with a password.
 */
export function OidcCallback() {
  const { t } = useTranslation()
  const router = useRouter()
  const params = useSearchParams()
  const { finishOidc, secondStep } = useAuthStore()
  const [error, setError] = useState<string | null>(null)
  const sent = useRef(false)

  useEffect(() => {
    // The code works once: never send it twice (strict mode runs effects twice).
    if (sent.current) return
    sent.current = true
    const code = params.get('code')
    const state = params.get('state')
    if (params.get('error') || !code || !state) {
      setError(t('accounts.ssoCancelled'))
      return
    }
    void finishOidc(code, state).then((result) => {
      if (!result.ok) {
        setError(
          result.status === 429
            ? t('authSession.tooManyAttempts', { seconds: result.retryAfterSeconds ?? 30 })
            : result.detail || t('accounts.ssoFailed')
        )
      } else if (result.outcome === 'signed-in') {
        router.replace(consumeRedirectAfterLogin())
      } else if (result.outcome === 'failed') {
        setError(t('accounts.ssoFailed'))
      }
    })
  }, [params, finishOidc, router, t])

  if (secondStep) return <SecondStepForm />

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <CardTitle role="heading" aria-level={1}>{t('accounts.ssoTitle')}</CardTitle>
          {!error && <CardDescription>{t('accounts.ssoFinishing')}</CardDescription>}
        </CardHeader>
        <CardContent className="space-y-4">
          {error ? (
            <>
              <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
              <Link href="/login" className="block text-center text-sm underline underline-offset-2">
                {t('accounts.backToSignIn')}
              </Link>
            </>
          ) : (
            <div className="flex justify-center">
              <LoadingSpinner />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
