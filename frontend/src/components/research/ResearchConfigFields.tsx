'use client'

import { OptionalModelSelect } from '@/components/agents/shared'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { ResearchConfig } from '@/lib/api/agents'
import { useWebSearchProviders } from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

export const DEFAULT_RESEARCH_CONFIG: Required<
  Pick<
    ResearchConfig,
    'breadth' | 'depth' | 'time_budget_minutes' | 'max_pages' | 'pages_per_query' | 'use_web' | 'use_library' | 'auto_add_sources'
  >
> &
  ResearchConfig = {
  breadth: 3,
  depth: 2,
  time_budget_minutes: 10,
  max_pages: 12,
  pages_per_query: 2,
  use_web: true,
  use_library: true,
  auto_add_sources: 0,
  model_id: null,
  language: null,
  providers: null,
}

export type ResearchConfigDraft = typeof DEFAULT_RESEARCH_CONFIG

type NumberField = 'breadth' | 'depth' | 'time_budget_minutes' | 'max_pages' | 'pages_per_query' | 'auto_add_sources'

const LIMITS: Record<NumberField, [number, number]> = {
  breadth: [1, 6],
  depth: [1, 4],
  time_budget_minutes: [1, 60],
  max_pages: [1, 40],
  pages_per_query: [1, 5],
  auto_add_sources: [0, 20],
}

export function configFromStored(stored: Record<string, unknown> | undefined): ResearchConfigDraft {
  return { ...DEFAULT_RESEARCH_CONFIG, ...(stored as Partial<ResearchConfigDraft>) }
}

/** Clamp numbers into the ranges the server accepts. */
export function cleanConfig(config: ResearchConfigDraft): ResearchConfig {
  const result: ResearchConfigDraft = {
    ...config,
    language: config.language?.trim() || null,
    // No choice means every set-up web search service, in the Settings order.
    providers: config.providers?.length ? config.providers : null,
  }
  for (const [field, [min, max]] of Object.entries(LIMITS) as [NumberField, [number, number]][]) {
    const value = Math.round(Number(config[field]))
    result[field] = Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : DEFAULT_RESEARCH_CONFIG[field]
  }
  return result
}

export function ResearchConfigFields({
  value,
  onChange,
  idPrefix,
}: {
  value: ResearchConfigDraft
  onChange: (value: ResearchConfigDraft) => void
  idPrefix: string
}) {
  const { t } = useTranslation()
  const { data: providers } = useWebSearchProviders()
  const webProviders = (providers ?? []).filter((provider) => provider.kind === 'web' && provider.configured)
  const chosen = value.providers ?? []
  const toggleProvider = (name: string, checked: boolean) => {
    const next = checked ? [...chosen.filter((item) => item !== name), name] : chosen.filter((item) => item !== name)
    onChange({ ...value, providers: next.length ? next : null })
  }
  const number = (field: NumberField, label: string) => (
    <div className="space-y-1">
      <Label htmlFor={`${idPrefix}-${field}`}>{label}</Label>
      <Input
        id={`${idPrefix}-${field}`}
        type="number"
        min={LIMITS[field][0]}
        max={LIMITS[field][1]}
        value={value[field]}
        onChange={(event) => onChange({ ...value, [field]: Number(event.target.value) })}
      />
    </div>
  )
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        {number('breadth', t('agents.breadth'))}
        {number('depth', t('agents.depth'))}
        {number('time_budget_minutes', t('agents.timeBudget'))}
        {number('max_pages', t('agents.maxPages'))}
        {number('pages_per_query', t('agents.pagesPerQuery'))}
        {number('auto_add_sources', t('agents.autoAddSources'))}
      </div>
      <div className="flex flex-wrap gap-4">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={value.use_web} onCheckedChange={(checked) => onChange({ ...value, use_web: checked === true })} />
          {t('agents.useWeb')}
        </label>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={value.use_library} onCheckedChange={(checked) => onChange({ ...value, use_library: checked === true })} />
          {t('agents.useLibrary')}
        </label>
      </div>
      {value.use_web ? (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t('agents.searchServices')}</legend>
          {webProviders.length ? (
            <div className="flex flex-wrap gap-4">
              {webProviders.map((provider) => (
                <label key={provider.name} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={chosen.includes(provider.name)}
                    onCheckedChange={(checked) => toggleProvider(provider.name, checked === true)}
                  />
                  {provider.label}
                </label>
              ))}
            </div>
          ) : null}
          <p className="text-xs text-muted-foreground">
            {webProviders.length ? t('agents.searchServicesHint') : t('agents.searchServicesNone')}
          </p>
        </fieldset>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2">
        <OptionalModelSelect
          label={t('agents.model')}
          noneLabel={t('agents.defaultModel')}
          value={value.model_id}
          onChange={(model_id) => onChange({ ...value, model_id })}
        />
        <div className="space-y-1">
          <Label htmlFor={`${idPrefix}-language`}>{t('agents.reportLanguage')}</Label>
          <Input
            id={`${idPrefix}-language`}
            placeholder={t('agents.reportLanguagePlaceholder')}
            value={value.language ?? ''}
            onChange={(event) => onChange({ ...value, language: event.target.value })}
          />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">{t('agents.researchConfigHint')}</p>
    </div>
  )
}
