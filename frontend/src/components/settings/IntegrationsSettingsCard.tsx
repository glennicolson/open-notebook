'use client'

import { useState } from 'react'
import { Loader2, Send } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { IntegrationSettingsUpdate } from '@/lib/api/agents'
import { useIntegrationSettings, useTestEmail, useUpdateIntegrationSettings } from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

type Security = 'starttls' | 'ssl' | 'none'
type TextField = 'smtp_host' | 'smtp_username' | 'smtp_from' | 'smtp_sender_name' | 'caldav_url' | 'caldav_username'

/** Outgoing email (SMTP) and calendar (CalDAV) for agents and schedules. */
export function IntegrationsSettingsCard() {
  const { t } = useTranslation()
  const { data: settings } = useIntegrationSettings()
  const update = useUpdateIntegrationSettings()
  const testEmail = useTestEmail()
  const [draft, setDraft] = useState<IntegrationSettingsUpdate>({})
  const [testTo, setTestTo] = useState('')

  const text = (field: TextField) => (draft[field] ?? settings?.[field] ?? '') as string
  const port = draft.smtp_port ?? settings?.smtp_port ?? 587
  const security = (draft.smtp_security ?? settings?.smtp_security ?? 'starttls') as Security

  const field = (name: TextField, label: string, type = 'text', placeholder = '') => (
    <div className="space-y-1">
      <Label htmlFor={`integration-${name}`}>{label}</Label>
      <Input
        id={`integration-${name}`}
        type={type}
        placeholder={placeholder}
        value={text(name)}
        onChange={(event) => setDraft({ ...draft, [name]: event.target.value })}
      />
    </div>
  )

  const password = (name: 'smtp_password' | 'caldav_password', label: string, isSet: boolean | undefined) => (
    <div className="space-y-1">
      <Label htmlFor={`integration-${name}`}>{label}</Label>
      <Input
        id={`integration-${name}`}
        type="password"
        autoComplete="new-password"
        placeholder={isSet ? t('agents.keySaved') : ''}
        value={draft[name] ?? ''}
        onChange={(event) => setDraft({ ...draft, [name]: event.target.value })}
      />
      {isSet ? <p className="text-xs text-muted-foreground">{t('agents.passwordSavedHint')}</p> : null}
    </div>
  )

  const save = () => {
    // Blank password fields keep the saved password.
    const payload = Object.fromEntries(
      Object.entries(draft).filter(([key, value]) => !(key.endsWith('_password') && !value))
    ) as IntegrationSettingsUpdate
    update.mutate(payload, { onSuccess: () => setDraft({}) })
  }

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>{t('agents.integrationsTitle')}</CardTitle>
        <CardDescription>{t('agents.integrationsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <section className="space-y-3">
          <h3 className="text-sm font-medium">{t('agents.emailSection')}</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {field('smtp_host', t('agents.smtpHost'), 'text', 'smtp.example.com')}
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="integration-smtp-port">{t('agents.smtpPort')}</Label>
                <Input
                  id="integration-smtp-port"
                  type="number"
                  min={1}
                  max={65535}
                  value={port}
                  onChange={(event) => setDraft({ ...draft, smtp_port: Number(event.target.value) })}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="integration-smtp-security">{t('agents.smtpSecurity')}</Label>
                <Select value={security} onValueChange={(value) => setDraft({ ...draft, smtp_security: value as Security })}>
                  <SelectTrigger id="integration-smtp-security">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="starttls">STARTTLS</SelectItem>
                    <SelectItem value="ssl">SSL/TLS</SelectItem>
                    <SelectItem value="none">{t('agents.securityNone')}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            {field('smtp_username', t('agents.smtpUsername'))}
            {password('smtp_password', t('agents.smtpPassword'), settings?.smtp_password_set)}
            {field('smtp_from', t('agents.smtpFrom'), 'email', 'notebook@example.com')}
            {field('smtp_sender_name', t('agents.smtpSenderName'))}
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-56 flex-1 space-y-1">
              <Label htmlFor="integration-test-to">{t('agents.testEmailTo')}</Label>
              <Input
                id="integration-test-to"
                type="email"
                placeholder="you@example.com"
                value={testTo}
                onChange={(event) => setTestTo(event.target.value)}
              />
            </div>
            <Button
              variant="outline"
              disabled={!testTo.trim() || testEmail.isPending || !settings?.smtp_host}
              onClick={() => testEmail.mutate(testTo.trim())}
            >
              {testEmail.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Send className="mr-2 h-4 w-4" />}
              {t('agents.sendTestEmail')}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">{t('agents.testEmailHint')}</p>
        </section>

        <section className="space-y-3">
          <h3 className="text-sm font-medium">{t('agents.calendarSection')}</h3>
          <p className="text-xs text-muted-foreground">{t('agents.calendarHint')}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            {field('caldav_url', t('agents.caldavUrl'), 'url', 'https://calendar.example.com/dav/')}
            {field('caldav_username', t('agents.caldavUsername'))}
            {password('caldav_password', t('agents.caldavPassword'), settings?.caldav_password_set)}
          </div>
        </section>

        <div className="flex justify-end">
          <Button onClick={save} disabled={!settings || update.isPending || Object.keys(draft).length === 0}>
            {update.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
