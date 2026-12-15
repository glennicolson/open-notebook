'use client'

import { Suspense, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { CheckCircle2, Loader2, XCircle } from 'lucide-react'

import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { connectorsApi } from '@/lib/api/sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { parseOAuthCallback } from '@/lib/utils/sources-batch'

type Outcome =
  | { kind: 'working' }
  | { kind: 'ok'; account?: string | null }
  | { kind: 'failed'; message: string }

function OAuthCallback() {
  const { t } = useTranslation()
  const params = useSearchParams()
  const callback = useMemo(() => parseOAuthCallback(new URLSearchParams(params?.toString() ?? '')), [params])
  const [completed, setCompleted] = useState<Outcome>({ kind: 'working' })
  // A one-time code: never send it twice (React may run effects twice in dev).
  const sent = useRef(false)

  useEffect(() => {
    if (callback.kind !== 'code' || sent.current) return
    sent.current = true
    connectorsApi
      .completeOAuth(callback.state, callback.code)
      .then((result) => setCompleted({ kind: 'ok', account: result.account }))
      .catch((error: unknown) =>
        setCompleted({
          kind: 'failed',
          message: getApiErrorMessage(error, (key) => t(key), 'sourcesBatch.oauthFailed'),
        })
      )
  }, [callback, t])

  const outcome: Outcome =
    callback.kind === 'error'
      ? { kind: 'failed', message: t('sourcesBatch.oauthDenied', { error: callback.error }) }
      : callback.kind === 'missing'
        ? { kind: 'failed', message: t('sourcesBatch.oauthMissing') }
        : completed

  return (
    <Card className="max-w-lg">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {outcome.kind === 'working' && <Loader2 className="h-5 w-5 animate-spin" />}
          {outcome.kind === 'ok' && <CheckCircle2 className="h-5 w-5 text-primary" />}
          {outcome.kind === 'failed' && <XCircle className="h-5 w-5 text-destructive" />}
          {outcome.kind === 'working'
            ? t('sourcesBatch.oauthWorking')
            : outcome.kind === 'ok'
              ? t('sourcesBatch.oauthDone')
              : t('sourcesBatch.oauthFailed')}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {outcome.kind === 'ok' && outcome.account && (
          <p className="text-sm text-muted-foreground">
            {t('sourcesBatch.account', { account: outcome.account })}
          </p>
        )}
        {outcome.kind === 'failed' && (
          <p className="text-sm text-destructive break-words" role="alert">
            {outcome.message}
          </p>
        )}
        <Button asChild variant="outline">
          <Link href="/settings/connectors">{t('sourcesBatch.backToConnectors')}</Link>
        </Button>
      </CardContent>
    </Card>
  )
}

/** Where the OAuth provider sends the browser back after the user approves. */
export default function ConnectorOAuthPage() {
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          {/* useSearchParams needs a Suspense boundary in a prerendered route. */}
          <Suspense fallback={<LoadingSpinner size="lg" />}>
            <OAuthCallback />
          </Suspense>
        </div>
      </div>
    </AppShell>
  )
}
