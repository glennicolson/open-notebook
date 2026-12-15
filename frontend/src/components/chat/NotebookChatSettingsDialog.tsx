'use client'

import { useState } from 'react'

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
  CHAT_TOP_K_MAX,
  CHAT_TOP_K_MIN,
  type ChatPreset,
  type ChatSettings,
  type NotebookChatOptions,
  type RerankMode,
  type RetrievalMode,
  type Threshold,
} from '@/lib/api/chat-settings'
import {
  useChatPresets,
  useChatSettings,
  useNotebookChatSettings,
  useUpdateNotebookChatSettings,
} from '@/lib/hooks/use-chat-settings'
import { useTranslation } from '@/lib/hooks/use-translation'

import { ChatInstructionsField } from './ChatInstructionsField'
import { ChatOptionSelect } from './ChatOptionSelect'
import {
  DEFAULT_VALUE,
  labelOf,
  parseTopK,
  rerankOptions,
  retrievalModeOptions,
  thresholdOptions,
} from './chat-settings-options'

export interface NotebookChatSettingsDialogProps {
  notebookId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** Form state: DEFAULT_VALUE / '' mean "use the default". */
interface Draft {
  retrieval_mode: string
  top_k: string
  threshold: string
  rerank: string
  documents_only: string
  instructions: string
  preset_id: string
}

const EMPTY_DRAFT: Draft = {
  retrieval_mode: DEFAULT_VALUE,
  top_k: '',
  threshold: DEFAULT_VALUE,
  rerank: DEFAULT_VALUE,
  documents_only: DEFAULT_VALUE,
  instructions: '',
  preset_id: DEFAULT_VALUE,
}

function toDraft(options: NotebookChatOptions): Draft {
  return {
    retrieval_mode: options.retrieval_mode ?? DEFAULT_VALUE,
    top_k: options.top_k == null ? '' : String(options.top_k),
    threshold: options.threshold ?? DEFAULT_VALUE,
    rerank: options.rerank ?? DEFAULT_VALUE,
    documents_only:
      options.documents_only == null ? DEFAULT_VALUE : options.documents_only ? 'on' : 'off',
    instructions: options.instructions ?? '',
    preset_id: options.preset_id ?? DEFAULT_VALUE,
  }
}

const orNull = <Value extends string>(value: string) =>
  value === DEFAULT_VALUE ? null : (value as Value)

function toOptions(draft: Draft): NotebookChatOptions {
  return {
    retrieval_mode: orNull<RetrievalMode>(draft.retrieval_mode),
    top_k: parseTopK(draft.top_k),
    threshold: orNull<Threshold>(draft.threshold),
    rerank: orNull<RerankMode>(draft.rerank),
    documents_only: draft.documents_only === DEFAULT_VALUE ? null : draft.documents_only === 'on',
    instructions: draft.instructions.trim() || null,
    preset_id: orNull<string>(draft.preset_id),
  }
}

interface FormProps {
  notebookId: string
  options: NotebookChatOptions
  defaults: ChatSettings
  presets: ChatPreset[]
  onDone: () => void
}

function NotebookChatSettingsForm({ notebookId, options, defaults, presets, onDone }: FormProps) {
  const { t } = useTranslation()
  const update = useUpdateNotebookChatSettings(notebookId)
  const [draft, setDraft] = useState<Draft>(() => toDraft(options))

  const set = (field: keyof Draft) => (value: string) =>
    setDraft((current) => ({ ...current, [field]: value }))

  const modes = retrievalModeOptions(t)
  const thresholds = thresholdOptions(t)
  const reranks = rerankOptions(t)
  const documentsOnly = [
    { value: 'on', label: t('chatFeatures.notebookSettings.documentsOnlyOn') },
    { value: 'off', label: t('chatFeatures.notebookSettings.documentsOnlyOff') },
  ]
  const withDefault = (value: string) => t('chatFeatures.notebookSettings.useDefault', { value })

  const defaultPreset = defaults.preset_id
    ? presets.find((preset) => preset.id === defaults.preset_id)
    : undefined
  const defaultInstructions = (defaultPreset?.instructions ?? defaults.instructions).trim()
  const instructionsHint = defaultInstructions
    ? t('chatFeatures.notebookSettings.instructionsDefaultHint', {
        value:
          defaultInstructions.length > 120
            ? `${defaultInstructions.slice(0, 120)}…`
            : defaultInstructions,
      })
    : t('chatFeatures.notebookSettings.instructionsNoDefault')

  const save = () => update.mutate(toOptions(draft), { onSuccess: onDone })

  return (
    <>
      <div className="space-y-5">
        <div className="space-y-2">
          <Label htmlFor="nb-chat-mode">{t('chatFeatures.notebookSettings.retrievalModeLabel')}</Label>
          <ChatOptionSelect
            id="nb-chat-mode"
            value={draft.retrieval_mode}
            onChange={set('retrieval_mode')}
            options={modes}
            defaultLabel={withDefault(labelOf(modes, defaults.retrieval_mode))}
          />
          <p className="text-xs text-muted-foreground">
            {t('chatFeatures.notebookSettings.retrievalModeHint')}
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="nb-chat-top-k">{t('chatFeatures.notebookSettings.topKLabel')}</Label>
            <Input
              id="nb-chat-top-k"
              type="number"
              min={CHAT_TOP_K_MIN}
              max={CHAT_TOP_K_MAX}
              value={draft.top_k}
              placeholder={String(defaults.top_k)}
              onChange={(e) => set('top_k')(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              {draft.top_k.trim()
                ? t('chatFeatures.notebookSettings.topKHint')
                : withDefault(String(defaults.top_k))}
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="nb-chat-threshold">
              {t('chatFeatures.notebookSettings.thresholdLabel')}
            </Label>
            <ChatOptionSelect
              id="nb-chat-threshold"
              value={draft.threshold}
              onChange={set('threshold')}
              options={thresholds}
              defaultLabel={withDefault(labelOf(thresholds, defaults.threshold))}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="nb-chat-rerank">{t('chatFeatures.notebookSettings.rerankLabel')}</Label>
            <ChatOptionSelect
              id="nb-chat-rerank"
              value={draft.rerank}
              onChange={set('rerank')}
              options={reranks}
              defaultLabel={withDefault(labelOf(reranks, defaults.rerank))}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="nb-chat-documents-only">
              {t('chatFeatures.notebookSettings.documentsOnlyLabel')}
            </Label>
            <ChatOptionSelect
              id="nb-chat-documents-only"
              value={draft.documents_only}
              onChange={set('documents_only')}
              options={documentsOnly}
              defaultLabel={withDefault(labelOf(documentsOnly, defaults.documents_only ? 'on' : 'off'))}
            />
          </div>
        </div>

        <ChatInstructionsField
          idPrefix="nb-chat"
          instructions={draft.instructions}
          onInstructionsChange={set('instructions')}
          presetId={draft.preset_id}
          onPresetChange={set('preset_id')}
          presets={presets}
          noPresetLabel={t('chatFeatures.notebookSettings.presetDefault')}
          instructionsHint={instructionsHint}
        />
      </div>

      <DialogFooter className="gap-2 sm:justify-between">
        <Button type="button" variant="ghost" onClick={() => setDraft(EMPTY_DRAFT)}>
          {t('chatFeatures.notebookSettings.resetToDefaults')}
        </Button>
        <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={onDone}>
            {t('common.cancel')}
          </Button>
          <Button type="button" onClick={save} disabled={update.isPending}>
            {t('common.save')}
          </Button>
        </div>
      </DialogFooter>
    </>
  )
}

/** Per-notebook chat options; every field can fall back to the default. */
export function NotebookChatSettingsDialog({
  notebookId,
  open,
  onOpenChange,
}: NotebookChatSettingsDialogProps) {
  const { t } = useTranslation()
  const { data: settings, isError } = useNotebookChatSettings(notebookId, open)
  const { data: defaults } = useChatSettings(open)
  const { data: presets } = useChatPresets(open)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t('chatFeatures.notebookSettings.dialogTitle')}</DialogTitle>
          <DialogDescription>{t('chatFeatures.notebookSettings.dialogDescription')}</DialogDescription>
        </DialogHeader>
        {settings && defaults ? (
          <NotebookChatSettingsForm
            key={notebookId}
            notebookId={notebookId}
            options={settings.options}
            defaults={defaults}
            presets={presets ?? []}
            onDone={() => onOpenChange(false)}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            {isError ? t('chatFeatures.notebookSettings.loadFailed') : t('common.loading')}
          </p>
        )}
      </DialogContent>
    </Dialog>
  )
}
