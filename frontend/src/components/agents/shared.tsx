'use client'

import { useId } from 'react'

import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useModels } from '@/lib/hooks/use-models'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

// Radix Select cannot hold an empty value, so "none" has a sentinel.
const NONE = '__none__'

interface OptionalSelectProps {
  label?: string
  value: string | null | undefined
  onChange: (value: string | null) => void
  noneLabel: string
  disabled?: boolean
  className?: string
}

/** A language model, or none (the default model). */
export function OptionalModelSelect({ label, value, onChange, noneLabel, disabled, className }: OptionalSelectProps) {
  const id = useId()
  const { data: models = [] } = useModels()
  const language = models.filter((model) => model.type === 'language')
  return (
    <div className={cn('space-y-1', className)}>
      {label ? <Label htmlFor={id}>{label}</Label> : null}
      <Select
        value={value || NONE}
        onValueChange={(next) => onChange(next === NONE ? null : next)}
        disabled={disabled}
      >
        <SelectTrigger id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{noneLabel}</SelectItem>
          {language.map((model) => (
            <SelectItem key={model.id} value={model.id}>
              {model.name}
              <span className="ml-2 text-xs text-muted-foreground">{model.provider}</span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

/** A notebook, or none. */
export function OptionalNotebookSelect({ label, value, onChange, noneLabel, disabled, className }: OptionalSelectProps) {
  const id = useId()
  const { data: notebooks = [] } = useNotebooks(false)
  return (
    <div className={cn('space-y-1', className)}>
      {label ? <Label htmlFor={id}>{label}</Label> : null}
      <Select
        value={value || NONE}
        onValueChange={(next) => onChange(next === NONE ? null : next)}
        disabled={disabled}
      >
        <SelectTrigger id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={NONE}>{noneLabel}</SelectItem>
          {notebooks.map((notebook) => (
            <SelectItem key={notebook.id} value={notebook.id}>
              {notebook.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

/** How much a tool can do: reads stay quiet, the rest stand out. */
export function RiskBadge({ risk }: { risk: string }) {
  const { t } = useTranslation()
  const label =
    risk === 'read'
      ? t('agents.riskRead')
      : risk === 'write'
        ? t('agents.riskWrite')
        : risk === 'send'
          ? t('agents.riskSend')
          : risk === 'external'
            ? t('agents.riskExternal')
            : risk
  return (
    <Badge variant={risk === 'read' ? 'secondary' : risk === 'send' ? 'destructive' : 'outline'}>
      {label}
    </Badge>
  )
}

export function downloadBlob(content: BlobPart, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1_000)
}

export function formatWhen(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

export function ArgsPreview({ args }: { args: Record<string, unknown> }) {
  if (!args || Object.keys(args).length === 0) return null
  return (
    <pre className="max-h-48 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap break-all">
      {JSON.stringify(args, null, 2)}
    </pre>
  )
}
