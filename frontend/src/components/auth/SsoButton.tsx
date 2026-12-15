'use client'

import { useState } from 'react'
import { AlertCircle, LogIn } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { accountsApi } from '@/lib/api/accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatApiError } from '@/lib/utils/error-handler'

/** Where the provider sends the browser back to; the admin registers it there. */
export function oidcCallbackUrl(): string {
  return `${window.location.origin}/auth/oidc/callback`
}

/** "Sign in with …": asks the API where to go, then leaves for the provider. */
export function SsoButton({ name, disabled }: { name: string | null; disabled?: boolean }) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const start = async () => {
    setBusy(true)
    setError(null)
    try {
      const url = await accountsApi.startOidc(oidcCallbackUrl())
      window.location.assign(url)
    } catch (err) {
      setError(formatApiError(err))
      setBusy(false)
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <span className="h-px flex-1 bg-border" />
        {t('accounts.or')}
        <span className="h-px flex-1 bg-border" />
      </div>
      <Button type="button" variant="outline" className="w-full" onClick={() => void start()} disabled={busy || disabled}>
        <LogIn className="mr-2 h-4 w-4" />
        {name ? t('accounts.ssoSignInWith', { name }) : t('accounts.ssoSignIn')}
      </Button>
      {error && (
        <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
    </div>
  )
}
