'use client'

import { useState } from 'react'
import { BookmarkPlus } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { CHAT_INSTRUCTIONS_MAX_CHARS, type ChatPreset } from '@/lib/api/chat-settings'
import { useCreateChatPreset } from '@/lib/hooks/use-chat-settings'
import { useTranslation } from '@/lib/hooks/use-translation'

import { ChatOptionSelect } from './ChatOptionSelect'
import { DEFAULT_VALUE } from './chat-settings-options'

interface ChatInstructionsFieldProps {
  idPrefix: string
  instructions: string
  onInstructionsChange: (value: string) => void
  /** A preset id, or DEFAULT_VALUE for none. */
  presetId: string
  onPresetChange: (value: string) => void
  presets: ChatPreset[]
  /** Label of the "no preset" item. */
  noPresetLabel: string
  /** Shown under the text box. */
  instructionsHint?: string
}

/** Preset picker plus custom instructions, with "save as preset". */
export function ChatInstructionsField({
  idPrefix,
  instructions,
  onInstructionsChange,
  presetId,
  onPresetChange,
  presets,
  noPresetLabel,
  instructionsHint,
}: ChatInstructionsFieldProps) {
  const { t } = useTranslation()
  const createPreset = useCreateChatPreset()
  const [naming, setNaming] = useState(false)
  const [presetName, setPresetName] = useState('')

  const preset = presetId === DEFAULT_VALUE ? undefined : presets.find((p) => p.id === presetId)
  const presetOptions = presets.map((p) => ({ value: p.id, label: p.name }))
  // A preset that no longer exists still shows, so the select is not blank.
  if (presetId !== DEFAULT_VALUE && !preset) {
    presetOptions.push({ value: presetId, label: t('chatFeatures.notebookSettings.missingPreset') })
  }

  const savePreset = () => {
    const name = presetName.trim()
    const text = instructions.trim()
    if (!name || !text) return
    createPreset.mutate(
      { name, instructions: text },
      {
        onSuccess: (created) => {
          setNaming(false)
          setPresetName('')
          onPresetChange(created.id)
        },
      },
    )
  }

  return (
    <div className="space-y-3">
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-preset`}>{t('chatFeatures.notebookSettings.presetLabel')}</Label>
        <ChatOptionSelect
          id={`${idPrefix}-preset`}
          value={presetId}
          onChange={onPresetChange}
          options={presetOptions}
          defaultLabel={noPresetLabel}
        />
      </div>

      {presetId !== DEFAULT_VALUE ? (
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">
            {t('chatFeatures.notebookSettings.presetInUse')}
          </p>
          {preset && (
            <p
              className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-md border p-3 text-sm"
              data-testid="preset-instructions"
            >
              {preset.instructions}
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-instructions`}>
            {t('chatFeatures.notebookSettings.instructionsLabel')}
          </Label>
          <Textarea
            id={`${idPrefix}-instructions`}
            value={instructions}
            maxLength={CHAT_INSTRUCTIONS_MAX_CHARS}
            rows={4}
            placeholder={t('chatFeatures.notebookSettings.instructionsPlaceholder')}
            onChange={(e) => onInstructionsChange(e.target.value)}
          />
          <div className="flex items-start justify-between gap-3 text-xs text-muted-foreground">
            <span>{instructionsHint}</span>
            <span className="shrink-0 tabular-nums">
              {instructions.length}/{CHAT_INSTRUCTIONS_MAX_CHARS}
            </span>
          </div>
          {naming ? (
            <div className="flex items-center gap-2">
              <Input
                value={presetName}
                maxLength={200}
                autoFocus
                placeholder={t('chatFeatures.notebookSettings.presetNamePlaceholder')}
                aria-label={t('chatFeatures.notebookSettings.presetNameLabel')}
                onChange={(e) => setPresetName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    savePreset()
                  }
                  if (e.key === 'Escape') {
                    e.stopPropagation()
                    setNaming(false)
                  }
                }}
              />
              <Button
                type="button"
                size="sm"
                onClick={savePreset}
                disabled={!presetName.trim() || createPreset.isPending}
              >
                {t('common.save')}
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setNaming(false)}>
                {t('common.cancel')}
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!instructions.trim()}
              onClick={() => setNaming(true)}
            >
              <BookmarkPlus className="size-4" aria-hidden="true" />
              {t('chatFeatures.notebookSettings.saveAsPreset')}
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
