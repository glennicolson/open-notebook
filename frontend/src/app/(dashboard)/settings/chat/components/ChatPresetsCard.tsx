'use client'

import { useState } from 'react'
import { Pencil, Trash2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { CHAT_INSTRUCTIONS_MAX_CHARS, type ChatPreset } from '@/lib/api/chat-settings'
import {
  useChatPresets,
  useCreateChatPreset,
  useDeleteChatPreset,
  useUpdateChatPreset,
} from '@/lib/hooks/use-chat-settings'
import { useTranslation } from '@/lib/hooks/use-translation'

interface PresetEditorProps {
  initialName?: string
  initialInstructions?: string
  submitLabel: string
  pending: boolean
  onSubmit: (name: string, instructions: string, reset: () => void) => void
  onCancel?: () => void
}

function PresetEditor({
  initialName = '',
  initialInstructions = '',
  submitLabel,
  pending,
  onSubmit,
  onCancel,
}: PresetEditorProps) {
  const { t } = useTranslation()
  const [name, setName] = useState(initialName)
  const [instructions, setInstructions] = useState(initialInstructions)
  const ready = name.trim() && instructions.trim()

  const reset = () => {
    setName('')
    setInstructions('')
  }

  return (
    <div className="space-y-2">
      <Input
        value={name}
        maxLength={200}
        placeholder={t('chatFeatures.notebookSettings.presetNamePlaceholder')}
        aria-label={t('chatFeatures.notebookSettings.presetNameLabel')}
        onChange={(e) => setName(e.target.value)}
      />
      <Textarea
        value={instructions}
        maxLength={CHAT_INSTRUCTIONS_MAX_CHARS}
        rows={3}
        placeholder={t('chatFeatures.notebookSettings.instructionsPlaceholder')}
        aria-label={t('chatFeatures.notebookSettings.presetInstructionsLabel')}
        onChange={(e) => setInstructions(e.target.value)}
      />
      <div className="flex justify-end gap-2">
        {onCancel && (
          <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
            {t('common.cancel')}
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          disabled={!ready || pending}
          onClick={() => onSubmit(name.trim(), instructions.trim(), reset)}
        >
          {submitLabel}
        </Button>
      </div>
    </div>
  )
}

function PresetRow({ preset, onDelete }: { preset: ChatPreset; onDelete: () => void }) {
  const { t } = useTranslation()
  const update = useUpdateChatPreset()
  const [editing, setEditing] = useState(false)

  if (editing) {
    return (
      <li className="py-3" data-testid="chat-preset-row">
        <PresetEditor
          initialName={preset.name}
          initialInstructions={preset.instructions}
          submitLabel={t('common.save')}
          pending={update.isPending}
          onCancel={() => setEditing(false)}
          onSubmit={(name, instructions) =>
            update.mutate(
              { id: preset.id, data: { name, instructions } },
              { onSuccess: () => setEditing(false) },
            )
          }
        />
      </li>
    )
  }

  return (
    <li className="flex items-start gap-3 py-3" data-testid="chat-preset-row">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{preset.name}</p>
        <p className="line-clamp-2 whitespace-pre-wrap text-xs text-muted-foreground">
          {preset.instructions}
        </p>
      </div>
      <div className="flex shrink-0 gap-1">
        <Button
          size="icon"
          variant="ghost"
          onClick={() => setEditing(true)}
          aria-label={t('chatFeatures.notebookSettings.editPreset')}
        >
          <Pencil className="size-4" />
        </Button>
        <Button
          size="icon"
          variant="ghost"
          className="text-destructive"
          onClick={onDelete}
          aria-label={t('chatFeatures.notebookSettings.deletePreset')}
        >
          <Trash2 className="size-4" />
        </Button>
      </div>
    </li>
  )
}

/** Settings → Chat: named instruction sets a notebook or the default can use. */
export function ChatPresetsCard() {
  const { t } = useTranslation()
  const { data: presets, isLoading } = useChatPresets()
  const create = useCreateChatPreset()
  const remove = useDeleteChatPreset()
  const [toDelete, setToDelete] = useState<ChatPreset | null>(null)

  const list = presets ?? []

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('chatFeatures.notebookSettings.presetsTitle')}</CardTitle>
        <CardDescription>{t('chatFeatures.notebookSettings.presetsDescription')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <PresetEditor
          submitLabel={t('chatFeatures.notebookSettings.createPreset')}
          pending={create.isPending}
          onSubmit={(name, instructions, reset) =>
            create.mutate({ name, instructions }, { onSuccess: reset })
          }
        />
        {isLoading ? (
          <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
        ) : list.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('chatFeatures.notebookSettings.presetsEmpty')}</p>
        ) : (
          <ul className="divide-y">
            {list.map((preset) => (
              <PresetRow
                key={`${preset.id}:${preset.updated}`}
                preset={preset}
                onDelete={() => setToDelete(preset)}
              />
            ))}
          </ul>
        )}
      </CardContent>

      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(open) => {
          if (!open) setToDelete(null)
        }}
        title={t('chatFeatures.notebookSettings.deletePresetTitle')}
        description={t('chatFeatures.notebookSettings.deletePresetDescription', {
          name: toDelete?.name ?? '',
        })}
        confirmText={t('chatFeatures.notebookSettings.deletePreset')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => {
          if (!toDelete) return
          remove.mutate(toDelete.id, { onSuccess: () => setToDelete(null) })
        }}
      />
    </Card>
  )
}
