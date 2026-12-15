'use client'

import { useState } from 'react'
import { ArrowDown, ArrowUp, ExternalLink, Loader2 } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  useUpdateWebSearchSettings,
  useWebSearchProviders,
  useWebSearchSettings,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

type Options = Record<string, Record<string, string>>

const OPTION_LABEL_KEYS: Record<string, string> = {
  endpoint: 'agents.optionEndpoint',
  cx: 'agents.optionCx',
  base_url: 'agents.optionBaseUrl',
}

/**
 * Web search providers used by chat, agents and deep research: their API
 * keys (write-only), options, and the order they are tried in.
 */
export function WebSearchSettingsCard() {
  const { t } = useTranslation()
  const { data: settings } = useWebSearchSettings()
  const { data: allProviders = [] } = useWebSearchProviders()
  const update = useUpdateWebSearchSettings()
  const providers = allProviders.filter((provider) => provider.kind === 'web')

  const [orderDraft, setOrderDraft] = useState<string[] | null>(null)
  const [optionsDraft, setOptionsDraft] = useState<Options | null>(null)
  const [keys, setKeys] = useState<Record<string, string>>({})

  const savedOptions = (settings?.provider_options ?? {}) as Options
  const options = optionsDraft ?? savedOptions
  const order = orderDraft ?? settings?.web_providers ?? []
  const keysSet = new Set(settings?.keys_set ?? [])

  const setOption = (name: string, field: string, value: string) =>
    setOptionsDraft({ ...options, [name]: { ...(options[name] ?? {}), [field]: value } })

  const toggleUse = (name: string, on: boolean) =>
    setOrderDraft(on ? [...order.filter((item) => item !== name), name] : order.filter((item) => item !== name))

  const move = (index: number, delta: -1 | 1) => {
    const target = index + delta
    if (target < 0 || target >= order.length) return
    const copy = order.slice()
    ;[copy[index], copy[target]] = [copy[target], copy[index]]
    setOrderDraft(copy)
  }

  const save = (extraKeys?: Record<string, string>) => {
    // Only keys typed in are sent; an empty value (Remove key) deletes one.
    const typed = {
      ...Object.fromEntries(Object.entries(keys).filter(([, value]) => value.trim())),
      ...extraKeys,
    }
    update.mutate(
      {
        web_providers: order.length ? order : null,
        provider_options: options,
        ...(Object.keys(typed).length ? { api_keys: typed } : {}),
      },
      {
        onSuccess: () => {
          setOrderDraft(null)
          setOptionsDraft(null)
          setKeys({})
        },
      }
    )
  }

  const byName = new Map(providers.map((provider) => [provider.name, provider]))

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>{t('agents.webSearchTitle')}</CardTitle>
        <CardDescription>{t('agents.webSearchDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <p className="text-sm font-medium">{t('agents.webOrder')}</p>
          <p className="text-xs text-muted-foreground">{t('agents.webOrderHint')}</p>
          {order.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('agents.webOrderDefault')}</p>
          ) : (
            <ol className="space-y-1">
              {order.map((name, index) => (
                <li key={name} className="flex items-center gap-2 rounded-md border px-2 py-1 text-sm">
                  <span className="w-5 text-muted-foreground">{index + 1}.</span>
                  <span className="flex-1">{byName.get(name)?.label ?? name}</span>
                  <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={t('agents.moveUp')}
                    disabled={index === 0} onClick={() => move(index, -1)}>
                    <ArrowUp className="h-4 w-4" />
                  </Button>
                  <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={t('agents.moveDown')}
                    disabled={index === order.length - 1} onClick={() => move(index, 1)}>
                    <ArrowDown className="h-4 w-4" />
                  </Button>
                </li>
              ))}
            </ol>
          )}
        </div>

        <div className="space-y-3">
          {providers.map((provider) => (
            <div key={provider.name} className="space-y-2 rounded-md border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Checkbox
                  id={`web-use-${provider.name}`}
                  checked={order.includes(provider.name)}
                  onCheckedChange={(checked) => toggleUse(provider.name, checked === true)}
                />
                <Label htmlFor={`web-use-${provider.name}`} className="font-medium">
                  {provider.label}
                </Label>
                {provider.configured ? (
                  <Badge variant="secondary">{t('agents.ready')}</Badge>
                ) : (
                  <Badge variant="outline">{t('agents.notConfigured')}</Badge>
                )}
                {provider.docs_url ? (
                  <a
                    href={provider.docs_url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="ml-auto inline-flex items-center gap-1 text-xs text-primary hover:underline"
                  >
                    {t('agents.docs')}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ) : null}
              </div>
              <p className="text-xs text-muted-foreground">{provider.description}</p>
              {provider.option_fields.map((field) => (
                <div key={field} className="space-y-1">
                  <Label htmlFor={`web-${provider.name}-${field}`}>
                    {OPTION_LABEL_KEYS[field] ? t(OPTION_LABEL_KEYS[field]) : field}
                  </Label>
                  <Input
                    id={`web-${provider.name}-${field}`}
                    value={options[provider.name]?.[field] ?? ''}
                    onChange={(event) => setOption(provider.name, field, event.target.value)}
                  />
                </div>
              ))}
              {provider.needs_key ? (
                <div className="space-y-1">
                  <Label htmlFor={`web-key-${provider.name}`}>{t('agents.apiKey')}</Label>
                  <div className="flex gap-2">
                    <Input
                      id={`web-key-${provider.name}`}
                      type="password"
                      autoComplete="off"
                      placeholder={keysSet.has(provider.name) ? t('agents.keySaved') : ''}
                      value={keys[provider.name] ?? ''}
                      onChange={(event) => setKeys({ ...keys, [provider.name]: event.target.value })}
                    />
                    {keysSet.has(provider.name) ? (
                      <Button variant="outline" disabled={update.isPending} onClick={() => save({ [provider.name]: '' })}>
                        {t('agents.removeKey')}
                      </Button>
                    ) : null}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {keysSet.has(provider.name) ? t('agents.keySavedHint') : t('agents.keyHint')}
                  </p>
                </div>
              ) : null}
            </div>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">{t('agents.addressChangeHint')}</p>
        <div className="flex justify-end">
          <Button onClick={() => save()} disabled={!settings || update.isPending}>
            {update.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
