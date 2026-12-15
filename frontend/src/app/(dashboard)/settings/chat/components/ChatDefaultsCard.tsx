'use client'

import { useState } from 'react'

import { ChatInstructionsField } from '@/components/chat/ChatInstructionsField'
import { ChatOptionSelect } from '@/components/chat/ChatOptionSelect'
import {
  DEFAULT_VALUE,
  parseTopK,
  rerankOptions,
  retrievalModeOptions,
  thresholdOptions,
} from '@/components/chat/chat-settings-options'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  CHAT_TOKEN_BUDGET_MAX,
  CHAT_TOKEN_BUDGET_MIN,
  CHAT_TOP_K_MAX,
  CHAT_TOP_K_MIN,
  type ChatPreset,
  type ChatSettings,
  type RerankMode,
  type RetrievalMode,
  type Threshold,
} from '@/lib/api/chat-settings'
import { useChatPresets, useChatSettings, useUpdateChatSettings } from '@/lib/hooks/use-chat-settings'
import { useTranslation } from '@/lib/hooks/use-translation'

function parseBudget(value: string, fallback: number): number {
  const parsed = Number.parseInt(value, 10)
  if (Number.isNaN(parsed)) return fallback
  return Math.min(CHAT_TOKEN_BUDGET_MAX, Math.max(CHAT_TOKEN_BUDGET_MIN, parsed))
}

function DefaultsForm({ defaults, presets }: { defaults: ChatSettings; presets: ChatPreset[] }) {
  const { t } = useTranslation()
  const update = useUpdateChatSettings()
  const [retrievalMode, setRetrievalMode] = useState<string>(defaults.retrieval_mode)
  const [topK, setTopK] = useState(String(defaults.top_k))
  const [threshold, setThreshold] = useState<string>(defaults.threshold)
  const [rerank, setRerank] = useState<string>(defaults.rerank)
  const [documentsOnly, setDocumentsOnly] = useState(defaults.documents_only)
  const [instructions, setInstructions] = useState(defaults.instructions)
  const [presetId, setPresetId] = useState(defaults.preset_id ?? DEFAULT_VALUE)
  const [budget, setBudget] = useState(String(defaults.auto_token_budget))
  const [background, setBackground] = useState(defaults.background_completion)

  const save = () =>
    update.mutate({
      retrieval_mode: retrievalMode as RetrievalMode,
      top_k: parseTopK(topK) ?? defaults.top_k,
      threshold: threshold as Threshold,
      rerank: rerank as RerankMode,
      documents_only: documentsOnly,
      instructions: instructions.trim(),
      preset_id: presetId === DEFAULT_VALUE ? null : presetId,
      auto_token_budget: parseBudget(budget, defaults.auto_token_budget),
      background_completion: background,
    })

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Label htmlFor="chat-default-mode">{t('chatFeatures.notebookSettings.retrievalModeLabel')}</Label>
        <ChatOptionSelect
          id="chat-default-mode"
          value={retrievalMode}
          onChange={setRetrievalMode}
          options={retrievalModeOptions(t)}
        />
        <p className="text-xs text-muted-foreground">
          {t('chatFeatures.notebookSettings.retrievalModeHint')}
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="chat-default-top-k">{t('chatFeatures.notebookSettings.topKLabel')}</Label>
          <Input
            id="chat-default-top-k"
            type="number"
            min={CHAT_TOP_K_MIN}
            max={CHAT_TOP_K_MAX}
            value={topK}
            onChange={(e) => setTopK(e.target.value)}
          />
          <p className="text-xs text-muted-foreground">{t('chatFeatures.notebookSettings.topKHint')}</p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="chat-default-budget">{t('chatFeatures.notebookSettings.tokenBudgetLabel')}</Label>
          <Input
            id="chat-default-budget"
            type="number"
            min={CHAT_TOKEN_BUDGET_MIN}
            max={CHAT_TOKEN_BUDGET_MAX}
            step={1000}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            {t('chatFeatures.notebookSettings.tokenBudgetHint')}
          </p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="chat-default-threshold">{t('chatFeatures.notebookSettings.thresholdLabel')}</Label>
          <ChatOptionSelect
            id="chat-default-threshold"
            value={threshold}
            onChange={setThreshold}
            options={thresholdOptions(t)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="chat-default-rerank">{t('chatFeatures.notebookSettings.rerankLabel')}</Label>
          <ChatOptionSelect
            id="chat-default-rerank"
            value={rerank}
            onChange={setRerank}
            options={rerankOptions(t)}
          />
        </div>
      </div>

      <label className="flex cursor-pointer items-start gap-3">
        <Checkbox
          className="mt-0.5"
          checked={documentsOnly}
          onCheckedChange={(checked) => setDocumentsOnly(checked === true)}
        />
        <span>
          <span className="block text-sm font-medium">{t('chatFeatures.notebookSettings.documentsOnlyLabel')}</span>
          <span className="block text-xs text-muted-foreground">
            {t('chatFeatures.notebookSettings.documentsOnlyHint')}
          </span>
        </span>
      </label>

      <label className="flex cursor-pointer items-start gap-3">
        <Checkbox
          className="mt-0.5"
          checked={background}
          onCheckedChange={(checked) => setBackground(checked === true)}
        />
        <span>
          <span className="block text-sm font-medium">{t('chatFeatures.notebookSettings.backgroundLabel')}</span>
          <span className="block text-xs text-muted-foreground">
            {t('chatFeatures.notebookSettings.backgroundHint')}
          </span>
        </span>
      </label>

      <ChatInstructionsField
        idPrefix="chat-default"
        instructions={instructions}
        onInstructionsChange={setInstructions}
        presetId={presetId}
        onPresetChange={setPresetId}
        presets={presets}
        noPresetLabel={t('chatFeatures.notebookSettings.presetNone')}
        instructionsHint={t('chatFeatures.notebookSettings.instructionsHint')}
      />

      <div className="flex justify-end">
        <Button type="button" onClick={save} disabled={update.isPending}>
          {t('common.save')}
        </Button>
      </div>
    </div>
  )
}

/** Settings → Chat: the answer settings every notebook and Library Chat start from. */
export function ChatDefaultsCard() {
  const { t } = useTranslation()
  const { data: defaults, isLoading } = useChatSettings()
  const { data: presets } = useChatPresets()

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('chatFeatures.notebookSettings.defaultsTitle')}</CardTitle>
        <CardDescription>{t('chatFeatures.notebookSettings.defaultsDescription')}</CardDescription>
      </CardHeader>
      <CardContent>
        {defaults ? (
          <DefaultsForm key={JSON.stringify(defaults)} defaults={defaults} presets={presets ?? []} />
        ) : (
          <p className="text-sm text-muted-foreground">
            {isLoading ? t('common.loading') : t('chatFeatures.notebookSettings.loadFailed')}
          </p>
        )}
      </CardContent>
    </Card>
  )
}
