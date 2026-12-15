'use client'

import { FormEvent, useId, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertCircle, KeyRound, ShieldAlert, ShieldCheck, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { PasskeyInfo, PasskeyList } from '@/lib/api/passkeys'
import { LOGIN_ACCOUNT_KEY, useLoginAccount } from '@/lib/hooks/use-login-account'
import { PASSKEYS_KEY, usePasskeys } from '@/lib/hooks/use-passkeys'
import { PasskeyChangeResult, useAuthStore } from '@/lib/stores/auth-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { passkeysSupported } from '@/lib/webauthn'

type Translate = ReturnType<typeof useTranslation>['t']

export function refusalMessage(result: PasskeyChangeResult, t: Translate): string {
  if (result.passkeyError === 'duplicate') return t('passkeys.alreadyRegistered')
  if (result.passkeyError === 'unsupported') return t('passkeys.unsupported')
  if (result.passkeyError) return t('passkeys.cancelled')
  if (result.status === 429) {
    return t('authSession.tooManyAttempts', { seconds: result.retryAfterSeconds ?? 30 })
  }
  if (result.status === 401) return t('loginSettings.currentPasswordWrong')
  if (result.status === 0) return t('loginSettings.unreachable')
  // 400 and 409 carry the server's own sentence (which rule was broken).
  return result.detail || t('loginSettings.failed')
}

function Notice({ tone, children }: { tone: 'on' | 'off' | 'plain'; children: React.ReactNode }) {
  const style =
    tone === 'on'
      ? 'border-fern/30 bg-fern-tint'
      : tone === 'off'
        ? 'border-warn/30 bg-warn-tint'
        : ''
  const Icon = tone === 'off' ? ShieldAlert : ShieldCheck
  const iconStyle = tone === 'on' ? 'text-fern' : tone === 'off' ? 'text-warn' : 'text-muted-foreground'
  return (
    <div className={`flex items-start gap-2 rounded-md border p-3 text-sm ${style}`}>
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${iconStyle}`} />
      <span>{children}</span>
    </div>
  )
}

/** The codes are shown once: the dialog closes only on its own button. */
export function RecoveryCodesDialog({ codes, onClose }: { codes: string[] | null; onClose: () => void }) {
  const { t } = useTranslation()
  const copy = async () => {
    try {
      await navigator.clipboard.writeText((codes ?? []).join('\n'))
      toast.success(t('passkeys.copied'))
    } catch (error) {
      console.error('Could not copy the recovery codes:', error)
    }
  }
  return (
    <Dialog open={codes !== null} onOpenChange={() => undefined}>
      <DialogContent
        showCloseButton={false}
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>{t('passkeys.codesDialogTitle')}</DialogTitle>
          <DialogDescription>{t('passkeys.codesDialogDesc')}</DialogDescription>
        </DialogHeader>
        <ul
          data-testid="recovery-codes"
          className="grid grid-cols-1 gap-x-6 gap-y-1 rounded-md border bg-muted p-3 font-mono text-sm sm:grid-cols-2"
        >
          {(codes ?? []).map((code) => (
            <li key={code}>{code}</li>
          ))}
        </ul>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => void copy()}>
            {t('passkeys.copyCodes')}
          </Button>
          <Button type="button" onClick={onClose}>
            {t('passkeys.codesSaved')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function PasskeyRow({
  passkey,
  disabled,
  onRemove,
}: {
  passkey: PasskeyInfo
  disabled: boolean
  onRemove: () => void
}) {
  const { t, language } = useTranslation()
  const day = (value?: string | null) => (value ? new Date(value).toLocaleDateString(language) : '')
  return (
    <li className="flex items-center gap-3 rounded-md border p-3">
      <KeyRound className="h-4 w-4 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{passkey.name}</div>
        <div className="text-xs text-muted-foreground">
          {t('passkeys.worksAt', { origin: passkey.origin })}
          {passkey.created ? ` · ${t('passkeys.added', { date: day(passkey.created) })}` : ''}
          {' · '}
          {passkey.last_used
            ? t('passkeys.lastUsed', { date: day(passkey.last_used) })
            : t('passkeys.neverUsed')}
        </div>
      </div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={onRemove}
        disabled={disabled}
        aria-label={`${t('passkeys.remove')}: ${passkey.name}`}
      >
        <Trash2 className="mr-1 h-4 w-4" />
        {t('passkeys.remove')}
      </Button>
    </li>
  )
}

function ManagePasskeys({ list, onChanged }: { list: PasskeyList; onChanged: () => void }) {
  const { t } = useTranslation()
  const id = useId()
  const { addPasskey, removePasskey, newRecoveryCodes } = useAuthStore()
  const [currentPassword, setCurrentPassword] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [removing, setRemoving] = useState<PasskeyInfo | null>(null)
  const [confirmCodes, setConfirmCodes] = useState(false)

  const supported = passkeysSupported()
  const origin = typeof window !== 'undefined' ? window.location.origin : ''
  const passkeys = list.passkeys ?? []
  const full = passkeys.length >= (list.max_passkeys || 20)

  /** Every change needs the current password; say so instead of sending nothing. */
  const withPassword = async (action: (password: string) => Promise<PasskeyChangeResult>) => {
    if (!currentPassword) {
      setError(t('passkeys.passwordNeeded'))
      return null
    }
    setBusy(true)
    setError(null)
    const result = await action(currentPassword)
    setBusy(false)
    if (!result.ok) {
      setError(refusalMessage(result, t))
      return null
    }
    setCurrentPassword('')
    onChanged()
    return result
  }

  const add = async (event: FormEvent) => {
    event.preventDefault()
    const first = passkeys.length === 0
    const result = await withPassword((password) => addPasskey(password, name.trim()))
    if (!result) return
    setName('')
    toast.success(first ? t('passkeys.firstAddedToast') : t('passkeys.addedToast'))
    if (result.recoveryCodes?.length) setCodes(result.recoveryCodes)
  }

  const remove = async () => {
    const passkey = removing
    setRemoving(null)
    if (!passkey) return
    const result = await withPassword((password) => removePasskey(passkey.id, password))
    if (result) toast.success(t('passkeys.removed'))
  }

  const regenerate = async () => {
    setConfirmCodes(false)
    const result = await withPassword((password) => newRecoveryCodes(password))
    if (result?.recoveryCodes?.length) setCodes(result.recoveryCodes)
  }

  return (
    <div className="space-y-4">
      <Notice tone={passkeys.length > 0 ? 'on' : 'off'}>
        {passkeys.length > 0 ? t('passkeys.on') : t('passkeys.off')}
      </Notice>

      {passkeys.length > 0 && (
        <ul className="space-y-2" aria-label={t('passkeys.title')}>
          {passkeys.map((passkey) => (
            <PasskeyRow
              key={passkey.id}
              passkey={passkey}
              disabled={busy}
              onRemove={() => {
                if (!currentPassword) {
                  setError(t('passkeys.passwordNeeded'))
                  return
                }
                setError(null)
                setRemoving(passkey)
              }}
            />
          ))}
        </ul>
      )}

      <form onSubmit={add} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor={`${id}-current`}>{t('loginSettings.currentPassword')}</Label>
            <Input
              id={`${id}-current`}
              name="passkey-current-password"
              type="password"
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              disabled={busy}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${id}-name`}>{t('passkeys.name')}</Label>
            <Input
              id={`${id}-name`}
              name="passkey-name"
              autoComplete="off"
              maxLength={60}
              placeholder={t('passkeys.namePlaceholder')}
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={busy || !supported}
            />
          </div>
        </div>
        {supported ? (
          <p className="text-xs text-muted-foreground">{t('passkeys.addHint', { origin })}</p>
        ) : (
          <Notice tone="plain">{t('passkeys.unsupported')}</Notice>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        <Button type="submit" disabled={busy || !supported || full}>
          {busy ? <LoadingSpinner size="sm" /> : t('passkeys.add')}
        </Button>
      </form>

      {passkeys.length > 0 && (
        <div className="space-y-2 border-t pt-4">
          <div className="text-sm font-medium">{t('passkeys.recoveryTitle')}</div>
          <p className="text-xs text-muted-foreground">{t('passkeys.recoveryDesc')}</p>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm" data-testid="recovery-codes-left">
              {t('passkeys.recoveryLeft', { count: list.recovery_codes_left ?? 0 })}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => {
                if (!currentPassword) {
                  setError(t('passkeys.passwordNeeded'))
                  return
                }
                setError(null)
                setConfirmCodes(true)
              }}
            >
              {t('passkeys.newCodes')}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">{t('passkeys.lostDevice')}</p>
        </div>
      )}

      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={t('passkeys.remove')}
        description={t(passkeys.length === 1 ? 'passkeys.removeLastConfirm' : 'passkeys.removeConfirm', {
          name: removing?.name ?? '',
        })}
        confirmText={t('passkeys.remove')}
        confirmVariant="destructive"
        onConfirm={() => void remove()}
      />
      <ConfirmDialog
        open={confirmCodes}
        onOpenChange={setConfirmCodes}
        title={t('passkeys.newCodes')}
        description={t('passkeys.newCodesConfirm')}
        confirmText={t('passkeys.newCodes')}
        onConfirm={() => void regenerate()}
      />
      <RecoveryCodesDialog codes={codes} onClose={() => setCodes(null)} />
    </div>
  )
}

/**
 * Passkeys: the second step of the instance's stored login (ADR-026). The
 * server keeps a public key per passkey and hashes of the recovery codes.
 */
export function PasskeysSettingsCard() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: account } = useLoginAccount()
  const stored = account?.source === 'database'
  const { data: list, isLoading, isError } = usePasskeys(stored)

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: PASSKEYS_KEY })
    void queryClient.invalidateQueries({ queryKey: LOGIN_ACCOUNT_KEY })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('passkeys.title')}</CardTitle>
        <CardDescription>{t('passkeys.description')}</CardDescription>
      </CardHeader>
      <CardContent>
        {account?.source === 'none' && <Notice tone="plain">{t('passkeys.needsLogin')}</Notice>}
        {account?.source === 'environment' && (
          <Notice tone="plain">{t('passkeys.fromConfiguration')}</Notice>
        )}
        {stored && isLoading && <LoadingSpinner />}
        {stored && isError && (
          <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{t('passkeys.loadFailed')}</span>
          </div>
        )}
        {stored && list && <ManagePasskeys list={list} onChanged={refresh} />}
      </CardContent>
    </Card>
  )
}
