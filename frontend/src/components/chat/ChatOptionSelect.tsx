'use client'

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'

import { DEFAULT_VALUE, type Option } from './chat-settings-options'

interface ChatOptionSelectProps {
  id: string
  value: string
  onChange: (value: string) => void
  options: Option<string>[]
  /** When set, the first item means "use the default" and shows this label. */
  defaultLabel?: string
  disabled?: boolean
}

/** A labelled choice for one chat setting, optionally with a "use the default" item. */
export function ChatOptionSelect({
  id,
  value,
  onChange,
  options,
  defaultLabel,
  disabled = false,
}: ChatOptionSelectProps) {
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger id={id} className="w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {defaultLabel !== undefined && <SelectItem value={DEFAULT_VALUE}>{defaultLabel}</SelectItem>}
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
