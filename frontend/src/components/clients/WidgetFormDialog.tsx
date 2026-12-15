'use client'

import { FormEvent, useState } from 'react'
import { Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { parseOrigins, type Widget, type WidgetWithKey } from '@/lib/api/widgets'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useCreateWidget, useUpdateWidget } from '@/lib/hooks/use-widgets'

import { WidgetKeyReveal } from './WidgetKeyReveal'

// Mirror the API's bounds (open_notebook/clients/widgets.py) so the browser
// stops an out-of-range value before the request.
const RATE_MIN = 1
const RATE_MAX = 120
const DAILY_MIN = 1
const DAILY_MAX = 100_000

interface WidgetFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Edit this widget; omit to create a new one. */
  widget?: Widget | null
}

interface FormState {
  name: string
  notebookId: string
  origins: string
  title: string
  welcome: string
  rate: string
  daily: string
}

const initialState = (widget?: Widget | null): FormState => ({
  name: widget?.name ?? '',
  notebookId: widget?.notebook_id ?? '',
  origins: (widget?.allowed_origins ?? []).join('\n'),
  title: widget?.title ?? '',
  welcome: widget?.welcome_message ?? '',
  rate: String(widget?.rate_limit_per_minute ?? 10),
  daily: String(widget?.daily_limit ?? 500),
})

const toInt = (value: string, min: number, max: number, fallback: number) => {
  const n = Number.parseInt(value, 10)
  return Number.isFinite(n) ? Math.min(Math.max(n, min), max) : fallback
}

export function WidgetFormDialog({ open, onOpenChange, widget }: WidgetFormDialogProps) {
  const { t } = useTranslation()
  const editing = !!widget
  const [form, setForm] = useState<FormState>(() => initialState(widget))
  // Set once the widget is created: the dialog then shows its key, once.
  const [created, setCreated] = useState<WidgetWithKey | null>(null)
  const { data: notebooks = [] } = useNotebooks(false)
  const createWidget = useCreateWidget()
  const updateWidget = useUpdateWidget()
  const busy = createWidget.isPending || updateWidget.isPending

  const origins = parseOrigins(form.origins)
  const valid = form.name.trim() !== '' && origins.length > 0 && (editing || form.notebookId !== '')

  const set = (field: keyof FormState) => (value: string) =>
    setForm((current) => ({ ...current, [field]: value }))

  const close = (next: boolean) => {
    onOpenChange(next)
    if (!next) {
      // The parent keeps this dialog mounted: start fresh next time.
      setCreated(null)
      setForm(initialState(widget))
    }
  }

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!valid || busy) return
    const common = {
      name: form.name.trim(),
      allowed_origins: origins,
      title: form.title.trim() || null,
      welcome_message: form.welcome.trim() || null,
      rate_limit_per_minute: toInt(form.rate, RATE_MIN, RATE_MAX, 10),
      daily_limit: toInt(form.daily, DAILY_MIN, DAILY_MAX, 500),
    }
    if (editing && widget) {
      updateWidget.mutate({ id: widget.id, payload: common }, { onSuccess: () => close(false) })
    } else {
      createWidget.mutate(
        { ...common, notebook_id: form.notebookId },
        { onSuccess: (data) => setCreated(data) }
      )
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-xl max-h-[90vh] overflow-y-auto">
        {created ? (
          <>
            <DialogHeader>
              <DialogTitle>{t('clients.widgets.createdTitle')}</DialogTitle>
              <DialogDescription>{created.name}</DialogDescription>
            </DialogHeader>
            <WidgetKeyReveal widget={created} />
            <DialogFooter>
              <Button onClick={() => close(false)}>{t('clients.widgets.done')}</Button>
            </DialogFooter>
          </>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <DialogHeader>
              <DialogTitle>
                {editing ? t('clients.widgets.editTitle') : t('clients.widgets.createTitle')}
              </DialogTitle>
              <DialogDescription>{t('clients.widgets.formDesc')}</DialogDescription>
            </DialogHeader>

            <div className="space-y-1.5">
              <Label htmlFor="widget-name">{t('clients.widgets.nameLabel')}</Label>
              <Input
                id="widget-name"
                value={form.name}
                maxLength={100}
                placeholder={t('clients.widgets.namePlaceholder')}
                onChange={(event) => set('name')(event.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="widget-notebook">{t('clients.widgets.notebookLabel')}</Label>
              {editing ? (
                <Input id="widget-notebook" value={widget?.notebook_name ?? ''} readOnly disabled />
              ) : (
                <Select value={form.notebookId} onValueChange={set('notebookId')}>
                  <SelectTrigger id="widget-notebook" className="w-full">
                    <SelectValue placeholder={t('clients.widgets.notebookPlaceholder')} />
                  </SelectTrigger>
                  <SelectContent>
                    {notebooks.map((notebook) => (
                      <SelectItem key={notebook.id} value={notebook.id}>
                        {notebook.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="widget-origins">{t('clients.widgets.originsLabel')}</Label>
              <Textarea
                id="widget-origins"
                rows={3}
                value={form.origins}
                placeholder="https://www.example.com"
                className="font-mono text-xs"
                onChange={(event) => set('origins')(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('clients.widgets.originsHint')}</p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="widget-title">{t('clients.widgets.titleLabel')}</Label>
              <Input
                id="widget-title"
                value={form.title}
                maxLength={100}
                onChange={(event) => set('title')(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('clients.widgets.titleHint')}</p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="widget-welcome">{t('clients.widgets.welcomeLabel')}</Label>
              <Textarea
                id="widget-welcome"
                rows={2}
                value={form.welcome}
                maxLength={500}
                onChange={(event) => set('welcome')(event.target.value)}
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="widget-rate">{t('clients.widgets.rateLabel')}</Label>
                <Input
                  id="widget-rate"
                  type="number"
                  min={RATE_MIN}
                  max={RATE_MAX}
                  value={form.rate}
                  onChange={(event) => set('rate')(event.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="widget-daily">{t('clients.widgets.dailyLabel')}</Label>
                <Input
                  id="widget-daily"
                  type="number"
                  min={DAILY_MIN}
                  max={DAILY_MAX}
                  value={form.daily}
                  onChange={(event) => set('daily')(event.target.value)}
                />
              </div>
            </div>
            <p className="text-xs text-muted-foreground">{t('clients.widgets.limitsHint')}</p>

            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => close(false)} disabled={busy}>
                {t('common.cancel')}
              </Button>
              <Button type="submit" disabled={!valid || busy}>
                {busy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                {editing ? t('common.save') : t('clients.widgets.createSubmit')}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
