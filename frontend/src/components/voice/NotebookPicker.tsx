'use client'

import { useEffect } from 'react'

import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useVoiceStore } from '@/lib/stores/voice-store'

interface NotebookPickerProps {
  value: string | null
  onChange: (id: string) => void
  disabled?: boolean
  id?: string
}

/** Choose the notebook a capture or recording goes into; remembers the last one. */
export function NotebookPicker({ value, onChange, disabled, id = 'capture-notebook' }: NotebookPickerProps) {
  const { t } = useTranslation()
  const { data: notebooks, isLoading } = useNotebooks(false)
  const lastNotebookId = useVoiceStore((s) => s.lastNotebookId)
  const hydrated = useVoiceStore((s) => s.hasHydrated)
  const setLastNotebookId = useVoiceStore((s) => s.setLastNotebookId)

  // Start with the last notebook used, or the most recent one.
  useEffect(() => {
    if (value || !hydrated || !notebooks?.length) return
    const remembered = notebooks.find((n) => n.id === lastNotebookId)
    onChange((remembered ?? notebooks[0]).id)
  }, [value, hydrated, notebooks, lastNotebookId, onChange])

  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{t('voice.capture.notebook')}</Label>
      <Select
        value={value ?? undefined}
        onValueChange={(next) => {
          setLastNotebookId(next)
          onChange(next)
        }}
        disabled={disabled || isLoading || !notebooks?.length}
      >
        <SelectTrigger id={id} className="w-full">
          <SelectValue
            placeholder={
              isLoading
                ? t('common.loading')
                : notebooks?.length
                  ? t('voice.capture.chooseNotebook')
                  : t('voice.capture.noNotebooks')
            }
          />
        </SelectTrigger>
        <SelectContent>
          {notebooks?.map((notebook) => (
            <SelectItem key={notebook.id} value={notebook.id}>
              {notebook.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}
