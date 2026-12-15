'use client'

import { useState } from 'react'
import { Copy, History, KeyRound, Pencil, Plus, Send, Trash2 } from 'lucide-react'
import { toast } from 'sonner'

import { formatWhen } from '@/components/agents/shared'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { Webhook } from '@/lib/api/agents'
import {
  useCreateWebhook,
  useDeleteWebhook,
  useRotateWebhookSecret,
  useTestWebhook,
  useUpdateWebhook,
  useWebhookDeliveries,
  useWebhookEvents,
  useWebhooks,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

function WebhookDialog({
  webhook,
  onClose,
  onSecret,
}: {
  webhook: Webhook | null
  onClose: () => void
  onSecret: (secret: string) => void
}) {
  const { t } = useTranslation()
  const { data: events = [] } = useWebhookEvents()
  const create = useCreateWebhook()
  const update = useUpdateWebhook()
  const [name, setName] = useState(webhook?.name ?? '')
  const [url, setUrl] = useState(webhook?.url ?? '')
  const [chosen, setChosen] = useState<string[]>(webhook?.events ?? [])

  const submit = () => {
    const payload = { name: name.trim(), url: url.trim(), events: chosen }
    if (webhook) {
      update.mutate({ id: webhook.id, payload }, { onSuccess: onClose })
    } else {
      create.mutate(payload, {
        onSuccess: (created) => {
          onClose()
          onSecret(created.secret)
        },
      })
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{webhook ? t('agents.editWebhook') : t('agents.addWebhook')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="webhook-name">{t('common.name')}</Label>
            <Input id="webhook-name" value={name} onChange={(event) => setName(event.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="webhook-url">{t('agents.webhookUrl')}</Label>
            <Input id="webhook-url" type="url" placeholder="https://hooks.example.com/notebook" value={url}
              onChange={(event) => setUrl(event.target.value)} />
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('agents.webhookEvents')}</legend>
            {events.map((event) => (
              <label key={event.name} className="flex items-start gap-2 text-sm">
                <Checkbox
                  checked={chosen.includes(event.name)}
                  onCheckedChange={(checked) =>
                    setChosen(checked === true ? [...chosen, event.name] : chosen.filter((item) => item !== event.name))
                  }
                />
                <span>
                  <span className="font-mono text-xs">{event.name}</span>
                  <span className="block text-xs text-muted-foreground">{event.description}</span>
                </span>
              </label>
            ))}
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!url.trim() || chosen.length === 0 || create.isPending || update.isPending}>
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function Deliveries({ webhook, onClose }: { webhook: Webhook; onClose: () => void }) {
  const { t } = useTranslation()
  const { data: deliveries = [], isLoading } = useWebhookDeliveries(webhook.id)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[80vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t('agents.deliveriesTitle', { name: webhook.name || webhook.url })}</DialogTitle>
        </DialogHeader>
        {!isLoading && deliveries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('agents.noDeliveries')}</p>
        ) : null}
        <div className="space-y-1">
          {deliveries.map((delivery) => (
            <div key={delivery.id} className="flex items-center gap-2 rounded-md border px-2 py-1 text-sm">
              <span className="font-mono text-xs">{delivery.event}</span>
              <Badge variant={delivery.status === 'delivered' ? 'secondary' : delivery.status === 'failed' ? 'destructive' : 'outline'}>
                {delivery.status}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {t('agents.attempts', { count: delivery.attempts.length })}
              </span>
              <span className="ml-auto text-xs text-muted-foreground">{formatWhen(delivery.updated || delivery.created)}</span>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Signed HTTP calls to other services when something happens here. */
export function WebhooksSettingsCard() {
  const { t } = useTranslation()
  const { data: webhooks = [] } = useWebhooks()
  const update = useUpdateWebhook()
  const remove = useDeleteWebhook()
  const rotate = useRotateWebhookSecret()
  const test = useTestWebhook()
  const [editing, setEditing] = useState<Webhook | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Webhook | null>(null)
  const [history, setHistory] = useState<Webhook | null>(null)
  const [secret, setSecret] = useState<string | null>(null)

  const runTest = (webhook: Webhook) =>
    test.mutate(webhook.id, {
      onSuccess: (result) => {
        if (result.status === 'delivered') {
          toast.success(t('agents.webhookTestOk', { status: result.http_status ?? '', ms: result.duration_ms ?? '' }))
        } else {
          toast.error(result.error || t('agents.webhookTestFailed', { status: result.http_status ?? '' }))
        }
      },
    })

  return (
    <Card className="mt-6">
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>{t('agents.webhooksTitle')}</CardTitle>
          <CardDescription>{t('agents.webhooksDesc')}</CardDescription>
        </div>
        <Button size="sm" onClick={() => setEditing('new')}>
          <Plus className="mr-2 h-4 w-4" />
          {t('agents.addWebhook')}
        </Button>
      </CardHeader>
      <CardContent className="space-y-2">
        {webhooks.length === 0 ? <p className="text-sm text-muted-foreground">{t('agents.noWebhooks')}</p> : null}
        {webhooks.map((webhook) => (
          <div key={webhook.id} className="flex flex-wrap items-center gap-2 rounded-md border p-3">
            <Checkbox
              checked={webhook.enabled}
              aria-label={t('agents.enabled')}
              onCheckedChange={(checked) => update.mutate({ id: webhook.id, payload: { enabled: checked === true } })}
            />
            <div className="min-w-0 flex-1">
              <div className="truncate font-medium">{webhook.name || webhook.url}</div>
              <div className="truncate text-xs text-muted-foreground">
                {webhook.url} · {webhook.events.join(', ')}
              </div>
            </div>
            {webhook.last_status ? (
              <Badge variant={webhook.last_status === 'delivered' ? 'secondary' : 'destructive'}>{webhook.last_status}</Badge>
            ) : null}
            <Button variant="ghost" size="icon" aria-label={t('agents.sendTest')} disabled={test.isPending} onClick={() => runTest(webhook)}>
              <Send className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('agents.deliveries')} onClick={() => setHistory(webhook)}>
              <History className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t('agents.rotateSecret')}
              disabled={rotate.isPending}
              onClick={() => rotate.mutate(webhook.id, { onSuccess: (data) => setSecret(data.secret) })}
            >
              <KeyRound className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('common.edit')} onClick={() => setEditing(webhook)}>
              <Pencil className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('common.delete')} onClick={() => setDeleting(webhook)}>
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
          </div>
        ))}
      </CardContent>

      {editing ? (
        <WebhookDialog webhook={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onSecret={setSecret} />
      ) : null}
      {history ? <Deliveries webhook={history} onClose={() => setHistory(null)} /> : null}

      <Dialog open={!!secret} onOpenChange={(open) => !open && setSecret(null)}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{t('agents.signingSecret')}</DialogTitle>
            <DialogDescription>{t('agents.signingSecretOnce')}</DialogDescription>
          </DialogHeader>
          <div className="flex gap-2">
            <Input readOnly value={secret ?? ''} className="font-mono text-xs" aria-label={t('agents.signingSecret')} />
            <Button
              variant="outline"
              size="icon"
              aria-label={t('common.copyToClipboard')}
              onClick={() =>
                navigator.clipboard.writeText(secret ?? '').then(
                  () => toast.success(t('agents.copied')),
                  () => toast.error(t('agents.copyFailed'))
                )
              }
            >
              <Copy className="h-4 w-4" />
            </Button>
          </div>
          <DialogFooter>
            <Button onClick={() => setSecret(null)}>{t('common.close')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteWebhookTitle')}
        description={t('agents.deleteWebhookDesc', { name: deleting?.name || deleting?.url || '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSettled: () => setDeleting(null) })}
      />
    </Card>
  )
}
