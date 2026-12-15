'use client'

import { useState } from 'react'
import { Loader2 } from 'lucide-react'

import { OptionalModelSelect, RiskBadge } from '@/components/agents/shared'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { AgentTool } from '@/lib/api/agents'
import {
  useAgentPlugins,
  useAgentSettings,
  useAgentTools,
  useUpdateAgentSettings,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

type Level = 'always' | 'ask' | 'never'
const GROUPS = ['builtin', 'mcp', 'plugin'] as const

/** What the agent may do on its own, what it must ask for, and what is off. */
export function AgentToolsSettingsCard() {
  const { t } = useTranslation()
  const { data: tools = [] } = useAgentTools()
  const { data: settings } = useAgentSettings()
  const { data: plugins = [] } = useAgentPlugins()
  const update = useUpdateAgentSettings()

  const [levels, setLevels] = useState<Record<string, Level>>({})
  const [browseDraft, setBrowseDraft] = useState<boolean | null>(null)
  const [modelDraft, setModelDraft] = useState<string | null | undefined>(undefined)

  const browse = browseDraft ?? settings?.browse_enabled ?? false
  const model = modelDraft === undefined ? (settings?.default_model_id ?? null) : modelDraft
  const levelOf = (tool: AgentTool): Level => levels[tool.name] ?? tool.level
  const dirty = Object.keys(levels).length > 0 || browseDraft !== null || modelDraft !== undefined

  const groupLabel = (group: string) =>
    group === 'builtin' ? t('agents.groupBuiltin') : group === 'mcp' ? t('agents.groupMcp') : t('agents.groupPlugin')

  const save = () =>
    update.mutate(
      {
        // The server replaces the whole map, so send the saved choices too.
        permissions: Object.keys(levels).length
          ? (Object.fromEntries(
              Object.entries({ ...(settings?.permissions ?? {}), ...levels }).filter(([name]) =>
                tools.some((tool) => tool.name === name)
              )
            ) as Record<string, Level>)
          : undefined,
        browse_enabled: browseDraft ?? undefined,
        ...(modelDraft !== undefined ? { default_model_id: modelDraft ?? '' } : {}),
      },
      {
        onSuccess: () => {
          setLevels({})
          setBrowseDraft(null)
          setModelDraft(undefined)
        },
      }
    )

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>{t('agents.toolsTitle')}</CardTitle>
        <CardDescription>{t('agents.toolsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <OptionalModelSelect
          className="max-w-sm"
          label={t('agents.defaultAgentModel')}
          noneLabel={t('agents.defaultModel')}
          value={model}
          onChange={setModelDraft}
          disabled={!settings}
        />

        <div className="flex items-start gap-2">
          <Checkbox
            id="agents-browse"
            checked={browse}
            disabled={!settings?.browse_installed}
            onCheckedChange={(checked) => setBrowseDraft(checked === true)}
          />
          <div className="space-y-0.5">
            <Label htmlFor="agents-browse">{t('agents.browseEnabled')}</Label>
            <p className="text-xs text-muted-foreground">
              {settings?.browse_installed ? t('agents.browseHint') : t('agents.browseNotInstalled')}
            </p>
          </div>
        </div>

        {GROUPS.map((group) => {
          const inGroup = tools.filter((tool) => tool.group === group)
          if (!inGroup.length) return null
          return (
            <div key={group} className="space-y-2">
              <p className="text-sm font-medium">{groupLabel(group)}</p>
              <div className="divide-y rounded-md border">
                {inGroup.map((tool) => (
                  <div key={tool.name} className="flex flex-wrap items-center gap-3 px-3 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 text-sm font-medium">
                        <span className="truncate">{tool.label}</span>
                        <RiskBadge risk={tool.risk} />
                        {!tool.available ? <Badge variant="outline">{t('agents.unavailable')}</Badge> : null}
                      </div>
                      <p className="truncate text-xs text-muted-foreground" title={tool.description}>
                        {tool.available ? tool.description : tool.unavailable_reason || tool.description}
                      </p>
                    </div>
                    <Select
                      value={levelOf(tool)}
                      onValueChange={(value) => setLevels({ ...levels, [tool.name]: value as Level })}
                    >
                      <SelectTrigger className="h-8 w-44" aria-label={t('agents.permissionFor', { tool: tool.label })}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="always">{t('agents.levelAlways')}</SelectItem>
                        <SelectItem value="ask">{t('agents.levelAsk')}</SelectItem>
                        <SelectItem value="never">{t('agents.levelNever')}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                ))}
              </div>
            </div>
          )
        })}

        <div className="flex justify-end">
          <Button onClick={save} disabled={!dirty || update.isPending}>
            {update.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </div>

        <div className="space-y-2 border-t pt-4">
          <p className="text-sm font-medium">{t('agents.pluginsTitle')}</p>
          <p className="text-xs text-muted-foreground">{t('agents.pluginsDesc')}</p>
          {plugins.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('agents.noPlugins')}</p>
          ) : (
            plugins.map((plugin) => (
              <div key={plugin.name} className="rounded-md border px-3 py-2 text-sm">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{plugin.name}</span>
                  <span className="truncate text-xs text-muted-foreground">{plugin.origin}</span>
                </div>
                {plugin.error ? (
                  <p className="text-xs text-destructive">{plugin.error}</p>
                ) : (
                  <p className="text-xs text-muted-foreground">{plugin.tools.join(', ')}</p>
                )}
              </div>
            ))
          )}
        </div>
      </CardContent>
    </Card>
  )
}
