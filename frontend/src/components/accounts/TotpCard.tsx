'use client'

import { FormEvent, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Smartphone } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RecoveryCodesDialog, refusalMessage } from '@/app/(dashboard)/settings/components/PasskeysSettingsCard'
import type { LoginAccountInfo } from '@/lib/api/accounts'
import { LOGIN_ACCOUNT_KEY } from '@/lib/hooks/use-login-account'
import { PASSKEYS_KEY } from '@/lib/hooks/use-passkeys'
import { TotpSetup, useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { CopyField, ErrorLine, PasswordConfirmField } from './common'

/**
 * The QR code as an image: the SVG comes from the API, but an <img> never
 * runs anything inside it, unlike markup put into the page.
 */
export function svgDataUri(svg: string): string {
  const bytes = new TextEncoder().encode(svg)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return `data:image/svg+xml;base64,${btoa(binary)}`
}

type Step = { kind: 'closed' } | { kind: 'password' } | { kind: 'scan'; setup: TotpSetup } | { kind: 'disable' }

/** An authenticator app (TOTP) as the second step of signing in. */
export function TotpCard({ account }: { account: LoginAccountInfo }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { startTotp, enableTotp, disableTotp } = useAuthStore()
  const [step, setStep] = useState<Step>({ kind: 'closed' })
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)

  const open = (next: Step) => {
    setPassword('')
    setCode('')
    setError(null)
    setStep(next)
  }
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: LOGIN_ACCOUNT_KEY })
    queryClient.invalidateQueries({ queryKey: PASSKEYS_KEY })
  }

  const begin = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const result = await startTotp(password)
    setBusy(false)
    if (!result.ok || !result.setup) {
      setError(refusalMessage(result, t))
      return
    }
    setPassword('')
    setStep({ kind: 'scan', setup: result.setup })
  }

  const confirm = async (event: FormEvent) => {
    event.preventDefault()
    if (step.kind !== 'scan') return
    setBusy(true)
    setError(null)
    const result = await enableTotp(step.setup.setup_token, code.trim())
    setBusy(false)
    if (!result.ok) {
      setError(result.status === 400 || result.status === 401 ? t('accounts.totpCodeWrong') : refusalMessage(result, t))
      return
    }
    setStep({ kind: 'closed' })
    refresh()
    toast.success(t('accounts.totpEnabled'))
    if (result.recoveryCodes?.length) setCodes(result.recoveryCodes)
  }

  const disable = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const result = await disableTotp(password)
    setBusy(false)
    if (!result.ok) {
      setError(refusalMessage(result, t))
      return
    }
    setStep({ kind: 'closed' })
    refresh()
    toast.success(t('accounts.totpDisabled'))
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Smartphone className="h-5 w-5" />
          {t('accounts.totpTitle')}
        </CardTitle>
        <CardDescription>{account.totp_enabled ? t('accounts.totpOn') : t('accounts.totpOff')}</CardDescription>
      </CardHeader>
      <CardContent>
        {account.totp_enabled ? (
          <Button variant="outline" onClick={() => open({ kind: 'disable' })}>
            {t('accounts.totpRemove')}
          </Button>
        ) : (
          <Button onClick={() => open({ kind: 'password' })}>{t('accounts.totpSetUp')}</Button>
        )}
      </CardContent>

      <Dialog open={step.kind !== 'closed'} onOpenChange={(isOpen) => !isOpen && !busy && setStep({ kind: 'closed' })}>
        <DialogContent>
          {step.kind === 'password' && (
            <form onSubmit={begin} className="space-y-4">
              <DialogHeader>
                <DialogTitle>{t('accounts.totpSetUp')}</DialogTitle>
                <DialogDescription>{t('accounts.totpPasswordDesc')}</DialogDescription>
              </DialogHeader>
              <PasswordConfirmField id="totp-password" value={password} onChange={setPassword} disabled={busy} />
              <ErrorLine>{error}</ErrorLine>
              <DialogFooter>
                <Button type="submit" disabled={busy || !password}>
                  {t('accounts.continue')}
                </Button>
              </DialogFooter>
            </form>
          )}

          {step.kind === 'scan' && (
            <form onSubmit={confirm} className="space-y-4">
              <DialogHeader>
                <DialogTitle>{t('accounts.totpScanTitle')}</DialogTitle>
                <DialogDescription>{t('accounts.totpScanDesc')}</DialogDescription>
              </DialogHeader>
              {/* The QR code has a transparent background and black modules: a
                  phone camera needs it on white in both themes, so this is
                  the one place a literal white is right. */}
              {/* eslint-disable-next-line @next/next/no-img-element -- a data: URI, nothing to optimize */}
              <img
                src={svgDataUri(step.setup.qr_svg)}
                alt={t('accounts.totpQrAlt')}
                className="mx-auto h-48 w-48 rounded-md bg-white p-2"
              />
              <CopyField id="totp-secret" label={t('accounts.totpSecret')} value={step.setup.secret} />
              <div className="space-y-1">
                <Label htmlFor="totp-code">{t('accounts.totpCodeLabel')}</Label>
                <Input
                  id="totp-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  className="font-mono"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  disabled={busy}
                />
              </div>
              <ErrorLine>{error}</ErrorLine>
              <DialogFooter>
                <Button type="submit" disabled={busy || !code.trim()}>
                  {t('accounts.totpConfirm')}
                </Button>
              </DialogFooter>
            </form>
          )}

          {step.kind === 'disable' && (
            <form onSubmit={disable} className="space-y-4">
              <DialogHeader>
                <DialogTitle>{t('accounts.totpRemove')}</DialogTitle>
                <DialogDescription>{t('accounts.totpRemoveDesc')}</DialogDescription>
              </DialogHeader>
              <PasswordConfirmField id="totp-off-password" value={password} onChange={setPassword} disabled={busy} />
              <ErrorLine>{error}</ErrorLine>
              <DialogFooter>
                <Button type="submit" variant="destructive" disabled={busy || !password}>
                  {t('accounts.totpRemove')}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>

      <RecoveryCodesDialog codes={codes} onClose={() => setCodes(null)} />
    </Card>
  )
}
