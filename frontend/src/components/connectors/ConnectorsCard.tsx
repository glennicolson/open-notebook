'use client'

import { useState } from 'react'
import { ExternalLink, KeyRound, Pencil, Plug, Plus, Trash2, Zap } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { OAUTH_CALLBACK_PATH, type Connector } from '@/lib/api/sources-batch'
import {
  useConnectorTypes,
  useConnectors,
  useDeleteConnector,
  useStartOAuth,
  useTestConnector,
} from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDateTime } from '@/lib/utils/date-locale'
import { connectorDocsUrl, statusKey } from '@/lib/utils/sources-batch'
import { ConnectorFormDialog } from './ConnectorFormDialog'

export function ConnectorsCard() {
  const { t, language } = useTranslation()
  const { data: types = [] } = useConnectorTypes()
  const { data: connectors = [], isLoading } = useConnectors()
  const testConnector = useTestConnector()
  const deleteConnector = useDeleteConnector()
  const startOAuth = useStartOAuth()
  // `formKey` remounts the form so each open starts clean.
  const [form, setForm] = useState<{ open: boolean; connector: Connector | null; formKey: number }>(
    { open: false, connector: null, formKey: 0 }
  )
  const [toDelete, setToDelete] = useState<Connector | null>(null)

  const openForm = (connector: Connector | null) =>
    setForm((current) => ({ open: true, connector, formKey: current.formKey + 1 }))

  const authorize = (connector: Connector) =>
    startOAuth.mutate(
      { id: connector.id, redirectUri: window.location.origin + OAUTH_CALLBACK_PATH },
      { onSuccess: (data) => window.location.assign(data.authorization_url) }
    )

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle className="flex items-center gap-2">
            <Plug className="h-5 w-5" />
            {t('sourcesBatch.connectorsTitle')}
          </CardTitle>
          <CardDescription>{t('sourcesBatch.connectorsDesc')}</CardDescription>
        </div>
        <Button size="sm" onClick={() => openForm(null)} disabled={types.length === 0}>
          <Plus className="mr-2 h-4 w-4" />
          {t('sourcesBatch.addConnector')}
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {!isLoading && connectors.length === 0 && (
          <p className="text-sm text-muted-foreground">{t('sourcesBatch.noConnectors')}</p>
        )}
        {connectors.map((connector) => {
          const type = types.find((item) => item.type === connector.type)
          const isOAuth = type?.auth === 'oauth'
          const key = statusKey(connector.status)
          const healthy = connector.status === 'ok'
          return (
            <div
              key={connector.id}
              className="rounded-md border border-border p-3 space-y-2"
              data-testid="connector-row"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{connector.name}</span>
                <span className="text-xs text-muted-foreground">{type?.label ?? connector.type}</span>
                <Badge variant={connector.status === 'error' ? 'destructive' : healthy ? 'default' : 'secondary'}>
                  {key ? t(key) : connector.status}
                </Badge>
              </div>
              {connector.account && (
                <p className="text-xs text-muted-foreground">
                  {t('sourcesBatch.account', { account: connector.account })}
                </p>
              )}
              {connector.last_sync_at && (
                <p className="text-xs text-muted-foreground">
                  {t('sourcesBatch.lastSync', { when: formatDateTime(connector.last_sync_at, language) })}
                </p>
              )}
              {connector.last_error && (
                <p className="text-xs text-destructive break-words">{connector.last_error}</p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {isOAuth && (
                  <Button
                    size="sm"
                    variant={connector.status === 'needs_auth' ? 'default' : 'outline'}
                    onClick={() => authorize(connector)}
                    disabled={startOAuth.isPending}
                  >
                    <KeyRound className="mr-2 h-4 w-4" />
                    {t('sourcesBatch.authorize')}
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => testConnector.mutate(connector.id)}
                  disabled={testConnector.isPending}
                >
                  <Zap className="mr-2 h-4 w-4" />
                  {t('sourcesBatch.testConnection')}
                </Button>
                <Button size="sm" variant="outline" onClick={() => openForm(connector)}>
                  <Pencil className="mr-2 h-4 w-4" />
                  {t('common.edit')}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-destructive"
                  onClick={() => setToDelete(connector)}
                >
                  <Trash2 className="mr-2 h-4 w-4" />
                  {t('common.delete')}
                </Button>
                {type?.docs_anchor && (
                  <a
                    href={connectorDocsUrl(type.docs_anchor)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                  >
                    {t('sourcesBatch.setupGuideShort')}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            </div>
          )
        })}
      </CardContent>

      {form.open && (
        <ConnectorFormDialog
          key={form.formKey}
          open={form.open}
          onOpenChange={(open) => setForm((current) => ({ ...current, open }))}
          types={types}
          connector={form.connector}
        />
      )}

      <ConfirmDialog
        open={!!toDelete}
        onOpenChange={(open) => !open && setToDelete(null)}
        title={t('sourcesBatch.deleteConnector')}
        description={t('sourcesBatch.deleteConnectorConfirm', { name: toDelete?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={deleteConnector.isPending}
        onConfirm={() =>
          toDelete && deleteConnector.mutate(toDelete.id, { onSuccess: () => setToDelete(null) })
        }
      />
    </Card>
  )
}
