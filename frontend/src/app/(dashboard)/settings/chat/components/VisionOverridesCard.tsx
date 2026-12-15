'use client'

import { ChatOptionSelect } from '@/components/chat/ChatOptionSelect'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import type { VisionOverrides } from '@/lib/api/chat-settings'
import { useUpdateVisionOverrides, useVisionOverrides } from '@/lib/hooks/use-chat-settings'
import { useModels } from '@/lib/hooks/use-models'
import { useTranslation } from '@/lib/hooks/use-translation'

const AUTO = 'auto'

/** Settings → Chat: say which language models can read images when the name rules guess wrong. */
export function VisionOverridesCard() {
  const { t } = useTranslation()
  const { data: models, isLoading: modelsLoading } = useModels()
  const { data: overrides, isLoading: overridesLoading } = useVisionOverrides()
  const update = useUpdateVisionOverrides()

  const languageModels = (models ?? []).filter((model) => model.type === 'language')
  const choices = [
    { value: AUTO, label: t('chatFeatures.notebookSettings.visionAuto') },
    { value: 'yes', label: t('chatFeatures.notebookSettings.visionYes') },
    { value: 'no', label: t('chatFeatures.notebookSettings.visionNo') },
  ]

  const change = (modelId: string, choice: string) => {
    const next: VisionOverrides = { ...(overrides ?? {}) }
    if (choice === AUTO) delete next[modelId]
    else next[modelId] = choice === 'yes'
    update.mutate(next)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('chatFeatures.notebookSettings.visionTitle')}</CardTitle>
        <CardDescription>{t('chatFeatures.notebookSettings.visionDescription')}</CardDescription>
      </CardHeader>
      <CardContent>
        {modelsLoading || overridesLoading ? (
          <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
        ) : languageModels.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('chatFeatures.notebookSettings.visionEmpty')}</p>
        ) : (
          <ul className="divide-y">
            {languageModels.map((model) => {
              const override = overrides?.[model.id]
              const value = override === undefined ? AUTO : override ? 'yes' : 'no'
              const selectId = `vision-${model.id}`
              return (
                <li key={model.id} className="flex items-center gap-3 py-2" data-testid="vision-row">
                  <label htmlFor={selectId} className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{model.name}</span>
                    <span className="block text-xs text-muted-foreground">{model.provider}</span>
                  </label>
                  <div className="w-56 shrink-0">
                    <ChatOptionSelect
                      id={selectId}
                      value={value}
                      options={choices}
                      disabled={update.isPending}
                      onChange={(choice) => change(model.id, choice)}
                    />
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
