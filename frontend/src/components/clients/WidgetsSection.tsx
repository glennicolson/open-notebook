'use client'

import { useState } from 'react'
import { KeyRound, Loader2, MessageSquareCode, Pencil, Plus, Trash2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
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
import type { Widget, WidgetWithKey } from '@/lib/api/widgets'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useRevokeWidget, useRotateWidgetKey, useWidgets } from '@/lib/hooks/use-widgets'
import { formatDateTime } from '@/lib/utils/date-locale'

import { WidgetFormDialog } from './WidgetFormDialog'
import { WidgetKeyReveal } from './WidgetKeyReveal'

type Confirm = { action: 'rotate' | 'revoke'; widget: Widget } | null

export function WidgetsSection() {
  const { t, language } = useTranslation()
  const { data: widgets = [], isLoading } = useWidgets()
  const rotate = useRotateWidgetKey()
  const revoke = useRevokeWidget()

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Widget | null>(null)
  // Bumped on every open, so the form starts from the widget being edited.
  const [formKey, setFormKey] = useState(0)
  const [confirm, setConfirm] = useState<Confirm>(null)
  const [rotated, setRotated] = useState<WidgetWithKey | null>(null)

  const openForm = (widget: Widget | null) => {
    setEditing(widget)
    setFormKey((key) => key + 1)
    setFormOpen(true)
  }

  const handleConfirm = () => {
    if (!confirm) return
    if (confirm.action === 'rotate') {
      rotate.mutate(confirm.widget.id, { onSuccess: (data) => setRotated(data) })
    } else {
      revoke.mutate(confirm.widget.id)
    }
    setConfirm(null)
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle className="flex items-center gap-2">
            <MessageSquareCode className="h-5 w-5" />
            {t('clients.widgets.title')}
          </CardTitle>
          <CardDescription>{t('clients.widgets.description')}</CardDescription>
        </div>
        <Button onClick={() => openForm(null)}>
          <Plus className="h-4 w-4 mr-1" />
          {t('clients.widgets.create')}
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('common.loading')}
          </div>
        ) : widgets.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('clients.widgets.empty')}</p>
        ) : (
          <ul className="divide-y rounded-md border">
            {widgets.map((widget) => (
              <li key={widget.id} className="p-4 space-y-2" data-testid="widget-row">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{widget.name}</span>
                      <Badge variant="secondary" className="font-mono">
                        {t('clients.widgets.keyHint', { hint: widget.key_hint })}
                      </Badge>
                    </div>
                    <p className="text-sm text-muted-foreground">
                      {t('clients.widgets.notebookValue', { name: widget.notebook_name })}
                    </p>
                    <p className="text-xs text-muted-foreground break-all font-mono">
                      {widget.allowed_origins.join(', ')}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" onClick={() => openForm(widget)}>
                      <Pencil className="h-4 w-4 mr-1" />
                      {t('common.edit')}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={rotate.isPending}
                      onClick={() => setConfirm({ action: 'rotate', widget })}
                    >
                      <KeyRound className="h-4 w-4 mr-1" />
                      {t('clients.widgets.rotate')}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="text-destructive"
                      disabled={revoke.isPending}
                      onClick={() => setConfirm({ action: 'revoke', widget })}
                    >
                      <Trash2 className="h-4 w-4 mr-1" />
                      {t('clients.widgets.revoke')}
                    </Button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                  <span>
                    {t('clients.widgets.usedToday', {
                      used: widget.used_today,
                      limit: widget.daily_limit,
                    })}
                  </span>
                  <span>{t('clients.widgets.ratePerMinute', { rate: widget.rate_limit_per_minute })}</span>
                  <span>{t('clients.widgets.totalUses', { count: widget.usage_count })}</span>
                  <span>
                    {widget.last_used
                      ? t('clients.widgets.lastUsed', {
                          date: formatDateTime(widget.last_used, language),
                        })
                      : t('clients.widgets.neverUsed')}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>

      <WidgetFormDialog
        key={formKey}
        open={formOpen}
        onOpenChange={setFormOpen}
        widget={editing}
      />

      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={
          confirm?.action === 'revoke'
            ? t('clients.widgets.revokeTitle')
            : t('clients.widgets.rotateTitle')
        }
        description={
          confirm?.action === 'revoke'
            ? t('clients.widgets.revokeDesc')
            : t('clients.widgets.rotateDesc')
        }
        confirmText={
          confirm?.action === 'revoke' ? t('clients.widgets.revoke') : t('clients.widgets.rotate')
        }
        confirmVariant={confirm?.action === 'revoke' ? 'destructive' : 'default'}
        onConfirm={handleConfirm}
      />

      <Dialog open={rotated !== null} onOpenChange={(open) => !open && setRotated(null)}>
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{t('clients.widgets.rotatedTitle')}</DialogTitle>
            <DialogDescription>{rotated?.name}</DialogDescription>
          </DialogHeader>
          {rotated ? <WidgetKeyReveal widget={rotated} /> : null}
          <DialogFooter>
            <Button onClick={() => setRotated(null)}>{t('clients.widgets.done')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}
