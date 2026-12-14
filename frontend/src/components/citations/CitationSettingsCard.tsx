'use client'

import { ShieldCheck } from 'lucide-react'

import { ModelSelector } from '@/components/common/ModelSelector'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { useCitationSettings, useUpdateCitationSettings } from '@/lib/hooks/use-citation-verification'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { CitationSettings } from '@/lib/types/citations'

type Toggle = 'enabled' | 'use_embeddings' | 'flag_uncited' | 'llm_entailment'

/** Settings for citation verification (ADR-022). Each change saves at once. */
export function CitationSettingsCard() {
  const { t } = useTranslation()
  const { data: settings } = useCitationSettings()
  const update = useUpdateCitationSettings()

  if (!settings) return null

  const rows: Array<{ field: Toggle; label: string; hint: string; disabled?: boolean }> = [
    { field: 'enabled', label: t('citations.settingEnabled'), hint: t('citations.settingEnabledHint') },
    {
      field: 'use_embeddings',
      label: t('citations.settingEmbeddings'),
      hint: t('citations.settingEmbeddingsHint'),
      disabled: !settings.enabled,
    },
    {
      field: 'flag_uncited',
      label: t('citations.settingUncited'),
      hint: t('citations.settingUncitedHint'),
      disabled: !settings.enabled,
    },
    {
      field: 'llm_entailment',
      label: t('citations.settingEntailment'),
      hint: t('citations.settingEntailmentHint'),
      disabled: !settings.enabled,
    },
  ]
  const save = (changes: Partial<CitationSettings>) => update.mutate(changes)

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <ShieldCheck className="size-4 text-fern" aria-hidden="true" />
          {t('citations.settingsTitle')}
        </CardTitle>
        <CardDescription>{t('citations.settingsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {rows.map(row => (
          <label key={row.field} className="flex cursor-pointer items-start gap-3">
            <Checkbox
              className="mt-0.5"
              checked={settings[row.field]}
              disabled={row.disabled || update.isPending}
              onCheckedChange={checked => save({ [row.field]: checked === true })}
            />
            <span>
              <span className="block text-sm font-medium">{row.label}</span>
              <span className="block text-xs text-muted-foreground">{row.hint}</span>
            </span>
          </label>
        ))}
        {settings.enabled && settings.llm_entailment && (
          <div className="max-w-sm pl-7">
            <ModelSelector
              label={t('citations.settingEntailmentModel')}
              modelType="language"
              value={settings.entailment_model ?? ''}
              onChange={value => save({ entailment_model: value || null })}
              placeholder={t('citations.settingEntailmentModelDefault')}
            />
          </div>
        )}
      </CardContent>
    </Card>
  )
}
