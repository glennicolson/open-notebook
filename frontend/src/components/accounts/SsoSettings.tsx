'use client'

import { FormEvent, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { oidcCallbackUrl } from '@/components/auth/SsoButton'
import type { OidcConfig } from '@/lib/api/accounts'
import { useDeleteOidcConfig, useOidcConfig, useSaveOidcConfig } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { CopyField, ErrorLine, NativeSelect, PasswordConfirmField } from './common'

/** One entry per line or comma, blanks dropped. */
const listFrom = (text: string) =>
  text
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean)

function SsoForm({ config }: { config: OidcConfig }) {
  const { t } = useTranslation()
  const save = useSaveOidcConfig()
  const remove = useDeleteOidcConfig()
  const [enabled, setEnabled] = useState(config.configured ? config.enabled : true)
  const [displayName, setDisplayName] = useState(config.display_name ?? '')
  const [issuer, setIssuer] = useState(config.issuer ?? '')
  const [clientId, setClientId] = useState(config.client_id ?? '')
  const [clientSecret, setClientSecret] = useState('')
  const [domains, setDomains] = useState((config.allowed_domains ?? []).join('\n'))
  const [emails, setEmails] = useState((config.allowed_emails ?? []).join('\n'))
  const [autoCreate, setAutoCreate] = useState(config.auto_create ?? false)
  const [defaultRole, setDefaultRole] = useState<'viewer' | 'editor'>(
    config.default_role === 'editor' ? 'editor' : 'viewer'
  )
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [confirmRemove, setConfirmRemove] = useState(false)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    save.mutate(
      {
        enabled,
        display_name: displayName.trim() || null,
        issuer: issuer.trim(),
        client_id: clientId.trim(),
        // Left empty, the stored secret is kept.
        client_secret: clientSecret ? clientSecret : null,
        allowed_domains: listFrom(domains),
        allowed_emails: listFrom(emails),
        auto_create: autoCreate,
        default_role: defaultRole,
        current_password: password,
      },
      {
        onSuccess: () => {
          setPassword('')
          setClientSecret('')
          toast.success(t('accounts.ssoSaved'))
        },
        onError: (err) => setError(getApiErrorMessage(err, t)),
      }
    )
  }

  return (
    <form onSubmit={submit} className="max-w-2xl space-y-4">
      <p className="text-sm text-muted-foreground">{t('accounts.ssoDesc')}</p>
      <CopyField id="sso-redirect" label={t('accounts.ssoRedirect')} value={oidcCallbackUrl()} />
      <label className="flex items-center gap-2 text-sm">
        <Checkbox checked={enabled} onCheckedChange={(on) => setEnabled(on === true)} />
        {t('accounts.ssoEnabled')}
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="sso-name">{t('accounts.ssoName')}</Label>
          <Input id="sso-name" maxLength={60} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sso-issuer">{t('accounts.ssoIssuer')}</Label>
          <Input
            id="sso-issuer"
            placeholder="https://id.example.com"
            value={issuer}
            onChange={(e) => setIssuer(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sso-client-id">{t('accounts.ssoClientId')}</Label>
          <Input id="sso-client-id" value={clientId} onChange={(e) => setClientId(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sso-client-secret">{t('accounts.ssoClientSecret')}</Label>
          <Input
            id="sso-client-secret"
            type="password"
            autoComplete="off"
            placeholder={config.has_client_secret ? t('accounts.ssoSecretKept') : ''}
            value={clientSecret}
            onChange={(e) => setClientSecret(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sso-domains">{t('accounts.ssoDomains')}</Label>
          <textarea
            id="sso-domains"
            rows={3}
            className="w-full rounded-md border border-input bg-card px-2 py-1 text-sm"
            value={domains}
            onChange={(e) => setDomains(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="sso-emails">{t('accounts.ssoEmails')}</Label>
          <textarea
            id="sso-emails"
            rows={3}
            className="w-full rounded-md border border-input bg-card px-2 py-1 text-sm"
            value={emails}
            onChange={(e) => setEmails(e.target.value)}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">{t('accounts.ssoAllowHint')}</p>
      <label className="flex items-center gap-2 text-sm">
        <Checkbox checked={autoCreate} onCheckedChange={(on) => setAutoCreate(on === true)} />
        {t('accounts.ssoAutoCreate')}
      </label>
      {autoCreate && (
        <div className="space-y-1">
          <Label htmlFor="sso-role">{t('accounts.ssoDefaultRole')}</Label>
          <NativeSelect id="sso-role" value={defaultRole} onChange={(e) => setDefaultRole(e.target.value === 'editor' ? 'editor' : 'viewer')}>
            <option value="viewer">{t('accounts.roleViewer')}</option>
            <option value="editor">{t('accounts.roleEditor')}</option>
          </NativeSelect>
        </div>
      )}
      <PasswordConfirmField id="sso-password" value={password} onChange={setPassword} disabled={save.isPending} />
      <ErrorLine>{error}</ErrorLine>
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending || !issuer.trim() || !clientId.trim() || !password}>
          {t('common.save')}
        </Button>
        {config.configured && (
          <Button type="button" variant="outline" onClick={() => setConfirmRemove(true)}>
            {t('accounts.ssoRemove')}
          </Button>
        )}
      </div>
      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        title={t('accounts.ssoRemove')}
        description={t('accounts.ssoRemoveDesc')}
        confirmText={t('accounts.ssoRemove')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => remove.mutate(undefined, { onSuccess: () => setConfirmRemove(false) })}
      />
    </form>
  )
}

/** Settings > Users > Single sign-on (OpenID Connect). */
export function SsoSettings() {
  const { data, isLoading } = useOidcConfig()
  if (isLoading || !data) return <LoadingSpinner />
  // A removed configuration starts the form over.
  return <SsoForm key={String(data.configured)} config={data} />
}
