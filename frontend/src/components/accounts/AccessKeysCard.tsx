'use client'

import { FormEvent, useState } from 'react'
import { KeySquare, Plus, Trash2 } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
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
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AccessKeyCreated, AccessKeyInfo, LoginAccountInfo, Role, SCOPES_FOR_ROLE, Scope } from '@/lib/api/accounts'
import { useAccessKeys, useCreateAccessKey, useDeleteAccessKey } from '@/lib/hooks/use-accounts'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { CopyField, ErrorLine, NativeSelect, PasswordConfirmField, useWhen } from './common'

const EXPIRY_CHOICES = ['30', '90', '365', ''] as const

function useScopeLabel() {
  const { t } = useTranslation()
  return (scope: string) =>
    scope === 'read'
      ? t('accounts.scopeRead')
      : scope === 'write'
        ? t('accounts.scopeWrite')
        : scope === 'admin'
          ? t('accounts.scopeAdmin')
          : scope
}

/** Shown once after a key is made: the token is never available again. */
export function NewKeyDialog({ created, onClose }: { created: AccessKeyCreated | null; onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <Dialog open={created !== null} onOpenChange={() => undefined}>
      <DialogContent
        showCloseButton={false}
        onEscapeKeyDown={(e) => e.preventDefault()}
        onInteractOutside={(e) => e.preventDefault()}
      >
        <DialogHeader>
          <DialogTitle>{t('accounts.keyCreatedTitle')}</DialogTitle>
          <DialogDescription>{t('accounts.keyCreatedDesc')}</DialogDescription>
        </DialogHeader>
        {created && (
          <div className="space-y-3">
            <CopyField id="new-access-key" label={created.key.name} value={created.token} />
            <p className="text-xs text-muted-foreground">{t('accounts.keyUsage')}</p>
            <pre className="overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs">
              Authorization: Bearer {created.token.slice(0, 8)}…
            </pre>
          </div>
        )}
        <DialogFooter>
          <Button type="button" onClick={onClose}>
            {t('accounts.keySaved')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function CreateKeyDialog({
  open,
  onOpenChange,
  account,
  onCreated,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  account: LoginAccountInfo
  onCreated: (created: AccessKeyCreated) => void
}) {
  const { t } = useTranslation()
  const scopeLabel = useScopeLabel()
  const create = useCreateAccessKey()
  const { data: notebooks } = useNotebooks(false)
  const allowed = SCOPES_FOR_ROLE[(account.role ?? 'viewer') as Role]
  const [name, setName] = useState('')
  const [scopes, setScopes] = useState<Scope[]>(['read'])
  const [notebookIds, setNotebookIds] = useState<string[]>([])
  const [expiry, setExpiry] = useState<string>('90')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  // An account that signs in only through single sign-on has no password:
  // the code from its authenticator app confirms instead.
  const useTotp = !account.has_password && account.totp_enabled

  const toggle = <T,>(list: T[], value: T, on: boolean) => (on ? [...list, value] : list.filter((v) => v !== value))

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    create.mutate(
      {
        name: name.trim(),
        scopes,
        notebook_ids: notebookIds.length ? notebookIds : null,
        expires_in_days: expiry ? Number(expiry) : null,
        current_password: useTotp ? null : password,
        totp_code: useTotp ? totpCode.trim() : null,
      },
      {
        onSuccess: (created) => {
          setName('')
          setScopes(['read'])
          setNotebookIds([])
          setPassword('')
          setTotpCode('')
          onCreated(created)
        },
        onError: (err) => setError(getApiErrorMessage(err, t)),
      }
    )
  }

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !create.isPending && onOpenChange(isOpen)}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <form onSubmit={submit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>{t('accounts.newKey')}</DialogTitle>
            <DialogDescription>{t('accounts.newKeyDesc')}</DialogDescription>
          </DialogHeader>
          <div className="space-y-1">
            <Label htmlFor="key-name">{t('accounts.keyName')}</Label>
            <Input id="key-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('accounts.keyScopes')}</legend>
            {allowed.map((scope) => (
              <label key={scope} className="flex items-center gap-2 text-sm">
                <Checkbox
                  checked={scopes.includes(scope)}
                  disabled={scope === 'read'}
                  onCheckedChange={(on) => setScopes(toggle(scopes, scope, on === true))}
                />
                {scopeLabel(scope)}
              </label>
            ))}
          </fieldset>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('accounts.keyNotebooks')}</legend>
            <p className="text-xs text-muted-foreground">{t('accounts.keyNotebooksHint')}</p>
            <div className="max-h-40 space-y-1 overflow-y-auto rounded-md border p-2">
              {(notebooks ?? []).map((notebook) => (
                <label key={notebook.id} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={notebookIds.includes(notebook.id)}
                    onCheckedChange={(on) => setNotebookIds(toggle(notebookIds, notebook.id, on === true))}
                  />
                  <span className="truncate">{notebook.name}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="space-y-1">
            <Label htmlFor="key-expiry">{t('accounts.keyExpiry')}</Label>
            <NativeSelect id="key-expiry" value={expiry} onChange={(e) => setExpiry(e.target.value)} className="w-full">
              {EXPIRY_CHOICES.map((days) => (
                <option key={days} value={days}>
                  {days ? t('accounts.inDays', { count: Number(days) }) : t('accounts.never')}
                </option>
              ))}
            </NativeSelect>
          </div>
          {useTotp ? (
            <div className="space-y-1">
              <Label htmlFor="key-totp">{t('accounts.totpCodeLabel')}</Label>
              <Input
                id="key-totp"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
              />
            </div>
          ) : (
            <PasswordConfirmField id="key-password" value={password} onChange={setPassword} disabled={create.isPending} />
          )}
          <ErrorLine>{error}</ErrorLine>
          <DialogFooter>
            <Button
              type="submit"
              disabled={create.isPending || !name.trim() || (useTotp ? !totpCode.trim() : !password)}
            >
              {t('accounts.createKey')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function KeyRow({ item, showOwner, onRevoke }: { item: AccessKeyInfo; showOwner: boolean; onRevoke: () => void }) {
  const { t } = useTranslation()
  const when = useWhen()
  const scopeLabel = useScopeLabel()
  return (
    <li className="flex items-center gap-3 rounded-md border p-3">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
          <span className="truncate">{item.name}</span>
          <span className="font-mono text-xs text-muted-foreground">{item.hint}</span>
          {item.scopes.map((scope) => (
            <Badge key={scope} variant="outline">
              {scopeLabel(scope)}
            </Badge>
          ))}
          {item.expired && <Badge variant="destructive">{t('accounts.expired')}</Badge>}
        </div>
        <div className="text-xs text-muted-foreground">
          {showOwner && item.username ? `${item.username} · ` : ''}
          {item.notebook_ids?.length
            ? t('accounts.keyLimited', { count: item.notebook_ids.length })
            : t('accounts.keyAllNotebooks')}
          {' · '}
          {t('accounts.keyDates', {
            used: when(item.last_used),
            expires: item.expires_at ? when(item.expires_at) : t('accounts.never'),
          })}
        </div>
      </div>
      <Button variant="outline" size="sm" onClick={onRevoke} aria-label={`${t('accounts.revoke')}: ${item.name}`}>
        <Trash2 className="mr-1 h-4 w-4" />
        {t('accounts.revoke')}
      </Button>
    </li>
  )
}

/**
 * Access keys: long-lived tokens for scripts and AI agents (MCP), each with
 * its own scopes and, if chosen, only some notebooks.
 */
export function AccessKeysCard({ account, isAdmin }: { account: LoginAccountInfo; isAdmin: boolean }) {
  const { t } = useTranslation()
  const [everyone, setEveryone] = useState(false)
  const { data: keys, isLoading } = useAccessKeys(everyone && isAdmin)
  const remove = useDeleteAccessKey()
  const [creating, setCreating] = useState(false)
  const [created, setCreated] = useState<AccessKeyCreated | null>(null)
  const [revoking, setRevoking] = useState<AccessKeyInfo | null>(null)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <KeySquare className="h-5 w-5" />
          {t('accounts.keysTitle')}
        </CardTitle>
        <CardDescription>{t('accounts.keysDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={() => setCreating(true)}>
            <Plus className="mr-1 h-4 w-4" />
            {t('accounts.newKey')}
          </Button>
          {isAdmin && (
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={everyone} onCheckedChange={(on) => setEveryone(on === true)} />
              {t('accounts.keysEveryone')}
            </label>
          )}
        </div>
        {isLoading && <LoadingSpinner />}
        {keys && keys.length === 0 && <p className="text-sm text-muted-foreground">{t('accounts.noKeys')}</p>}
        <ul className="space-y-2">
          {(keys ?? []).map((item) => (
            <KeyRow key={item.id} item={item} showOwner={everyone} onRevoke={() => setRevoking(item)} />
          ))}
        </ul>
      </CardContent>

      <CreateKeyDialog
        open={creating}
        onOpenChange={setCreating}
        account={account}
        onCreated={(result) => {
          setCreating(false)
          setCreated(result)
        }}
      />
      <NewKeyDialog created={created} onClose={() => setCreated(null)} />
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(isOpen) => !isOpen && setRevoking(null)}
        title={t('accounts.revokeKeyTitle')}
        description={t('accounts.revokeKeyDesc', { name: revoking?.name ?? '' })}
        confirmText={t('accounts.revoke')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => revoking && remove.mutate(revoking.id, { onSuccess: () => setRevoking(null) })}
      />
    </Card>
  )
}
