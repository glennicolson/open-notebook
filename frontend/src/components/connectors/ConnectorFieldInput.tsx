'use client'

import { Checkbox } from '@/components/ui/checkbox'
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
import type { ConnectorFieldSpec } from '@/lib/api/sources-batch'
import type { FieldValue } from '@/lib/utils/sources-batch'

interface ConnectorFieldInputProps {
  spec: ConnectorFieldSpec
  value: FieldValue
  onChange: (value: FieldValue) => void
  idPrefix: string
  /** Shown under a password field: a value is stored and a blank field keeps it. */
  storedHint?: string
  placeholder?: string
}

/**
 * One connector field, drawn from the API's field spec. Labels and help come
 * from the connector itself (they name the service's own settings), so they
 * are shown as the server sends them.
 */
export function ConnectorFieldInput({
  spec,
  value,
  onChange,
  idPrefix,
  storedHint,
  placeholder,
}: ConnectorFieldInputProps) {
  const id = `${idPrefix}-${spec.name}`
  const label = (
    <Label htmlFor={id}>
      {spec.label}
      {spec.required ? <span className="text-destructive"> *</span> : null}
    </Label>
  )
  const help = spec.help ? <p className="text-xs text-muted-foreground">{spec.help}</p> : null

  if (spec.kind === 'bool') {
    return (
      <div className="flex items-start gap-2">
        <Checkbox
          id={id}
          checked={value === true}
          onCheckedChange={(checked) => onChange(checked === true)}
        />
        <div className="space-y-0.5">
          {label}
          {help}
        </div>
      </div>
    )
  }

  if (spec.kind === 'select' && spec.options && spec.options.length > 0) {
    return (
      <div className="space-y-1">
        {label}
        <Select value={typeof value === 'string' ? value : ''} onValueChange={onChange}>
          <SelectTrigger id={id}>
            <SelectValue placeholder={placeholder} />
          </SelectTrigger>
          <SelectContent>
            {spec.options.map((option) => (
              <SelectItem key={option} value={option}>
                {option}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {help}
      </div>
    )
  }

  if (spec.kind === 'list') {
    const text = Array.isArray(value) ? value.join('\n') : String(value ?? '')
    return (
      <div className="space-y-1">
        {label}
        <Textarea
          id={id}
          rows={3}
          value={text}
          placeholder={placeholder}
          // Kept as typed (one per line); fieldValuesToPayload splits it on save.
          onChange={(event) => onChange(event.target.value)}
        />
        {help}
      </div>
    )
  }

  const inputType =
    spec.kind === 'password' ? 'password' : spec.kind === 'number' ? 'number' : spec.kind === 'url' ? 'url' : 'text'
  return (
    <div className="space-y-1">
      {label}
      <Input
        id={id}
        type={inputType}
        autoComplete={spec.kind === 'password' ? 'new-password' : 'off'}
        value={value === null || value === undefined ? '' : String(value)}
        placeholder={placeholder}
        onChange={(event) =>
          onChange(
            spec.kind === 'number' && event.target.value !== ''
              ? Number(event.target.value)
              : event.target.value
          )
        }
      />
      {storedHint ? <p className="text-xs text-muted-foreground">{storedHint}</p> : null}
      {help}
    </div>
  )
}
