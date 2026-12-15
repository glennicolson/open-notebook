'use client'

import { useState } from 'react'
import { X } from 'lucide-react'

import { ChatOptionSelect } from '@/components/chat/ChatOptionSelect'
import { ModelSelector } from '@/components/common/ModelSelector'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { RoutingSettingsUpdate } from '@/lib/api/chat-settings'
import {
  useChatRouting,
  usePreviewChatRouting,
  useUpdateChatRouting,
} from '@/lib/hooks/use-chat-settings'
import { useTranslation } from '@/lib/hooks/use-translation'

interface ModelFieldProps {
  label: string
  hint: string
  value: string | null
  disabled: boolean
  onChange: (value: string | null) => void
}

function ModelField({ label, hint, value, disabled, onChange }: ModelFieldProps) {
  const { t } = useTranslation()
  return (
    <div className="space-y-1">
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1">
          <ModelSelector
            label={label}
            modelType="language"
            value={value ?? ''}
            disabled={disabled}
            placeholder={t('chatFeatures.notebookSettings.noModel')}
            onChange={(next) => onChange(next || null)}
          />
        </div>
        {value && (
          <Button
            type="button"
            size="icon"
            variant="ghost"
            disabled={disabled}
            aria-label={t('chatFeatures.notebookSettings.clearModel')}
            onClick={() => onChange(null)}
          >
            <X className="size-4" />
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{hint}</p>
    </div>
  )
}

function RouterTest() {
  const { t } = useTranslation()
  const preview = usePreviewChatRouting()
  const [question, setQuestion] = useState('')

  const run = () => {
    const text = question.trim()
    if (text) preview.mutate({ question: text })
  }

  const result = preview.data
  const decision = result?.decision

  return (
    <div className="space-y-3 rounded-md border p-4">
      <div>
        <p className="text-sm font-medium">{t('chatFeatures.notebookSettings.testRouterTitle')}</p>
        <p className="text-xs text-muted-foreground">{t('chatFeatures.notebookSettings.testRouterHint')}</p>
      </div>
      <div className="flex gap-2">
        <Input
          value={question}
          maxLength={20000}
          placeholder={t('chatFeatures.notebookSettings.testRouterPlaceholder')}
          aria-label={t('chatFeatures.notebookSettings.testRouterPlaceholder')}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') run()
          }}
        />
        <Button type="button" onClick={run} disabled={!question.trim() || preview.isPending}>
          {t('chatFeatures.notebookSettings.testRouterButton')}
        </Button>
      </div>
      {result && (
        <div className="space-y-1 text-sm" data-testid="router-test-result">
          {decision ? (
            <>
              <p className="flex flex-wrap items-center gap-2">
                <Badge variant="secondary">
                  {decision.tier === 'strong'
                    ? t('chatFeatures.notebookSettings.tierStrong')
                    : t('chatFeatures.notebookSettings.tierFast')}
                </Badge>
                <span className="font-medium">{decision.model_name}</span>
                <span className="text-xs text-muted-foreground">{decision.provider}</span>
              </p>
              <p className="text-muted-foreground">
                {t('chatFeatures.notebookSettings.testRouterReason', { reason: decision.reason })}
              </p>
            </>
          ) : (
            <p className="text-muted-foreground">{t('chatFeatures.notebookSettings.testRouterNoModels')}</p>
          )}
          {!result.enabled && (
            <p className="text-xs text-muted-foreground">{t('chatFeatures.notebookSettings.testRouterOff')}</p>
          )}
        </div>
      )}
    </div>
  )
}

/** Settings → Chat: send simple questions to a fast model and hard ones to a strong one. */
export function ChatRoutingCard() {
  const { t } = useTranslation()
  const { data: routing, isLoading } = useChatRouting()
  const update = useUpdateChatRouting()
  const save = (data: RoutingSettingsUpdate) => update.mutate(data)

  const classifiers = [
    { value: 'rules', label: t('chatFeatures.notebookSettings.classifierRules') },
    { value: 'llm', label: t('chatFeatures.notebookSettings.classifierLlm') },
  ]

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('chatFeatures.notebookSettings.routingTitle')}</CardTitle>
        <CardDescription>{t('chatFeatures.notebookSettings.routingDescription')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {routing ? (
          <>
            <label className="flex cursor-pointer items-start gap-3">
              <Checkbox
                className="mt-0.5"
                checked={routing.enabled}
                disabled={update.isPending}
                onCheckedChange={(checked) => save({ enabled: checked === true })}
              />
              <span>
                <span className="block text-sm font-medium">
                  {t('chatFeatures.notebookSettings.routingEnabledLabel')}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {t('chatFeatures.notebookSettings.routingEnabledHint')}
                </span>
              </span>
            </label>
            <div className="grid gap-4 sm:grid-cols-2">
              <ModelField
                label={t('chatFeatures.notebookSettings.fastModelLabel')}
                hint={t('chatFeatures.notebookSettings.fastModelHint')}
                value={routing.fast_model}
                disabled={update.isPending}
                onChange={(value) => save({ fast_model: value })}
              />
              <ModelField
                label={t('chatFeatures.notebookSettings.strongModelLabel')}
                hint={t('chatFeatures.notebookSettings.strongModelHint')}
                value={routing.strong_model}
                disabled={update.isPending}
                onChange={(value) => save({ strong_model: value })}
              />
              <div className="space-y-2">
                <Label htmlFor="chat-routing-classifier">
                  {t('chatFeatures.notebookSettings.classifierLabel')}
                </Label>
                <ChatOptionSelect
                  id="chat-routing-classifier"
                  value={routing.classifier}
                  options={classifiers}
                  disabled={update.isPending}
                  onChange={(value) => save({ classifier: value === 'llm' ? 'llm' : 'rules' })}
                />
                <p className="text-xs text-muted-foreground">
                  {t('chatFeatures.notebookSettings.classifierHint')}
                </p>
              </div>
              {routing.classifier === 'llm' && (
                <ModelField
                  label={t('chatFeatures.notebookSettings.classifierModelLabel')}
                  hint={t('chatFeatures.notebookSettings.classifierModelHint')}
                  value={routing.classifier_model}
                  disabled={update.isPending}
                  onChange={(value) => save({ classifier_model: value })}
                />
              )}
            </div>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            {isLoading ? t('common.loading') : t('chatFeatures.notebookSettings.loadFailed')}
          </p>
        )}
        <RouterTest />
      </CardContent>
    </Card>
  )
}
