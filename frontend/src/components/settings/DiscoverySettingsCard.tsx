'use client'

import { useState } from 'react'
import { Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  useDiscoveryProviders,
  useDiscoverySettings,
  useUpdateDiscoverySettings,
} from '@/lib/hooks/use-living'
import { useTranslation } from '@/lib/hooks/use-translation'

export function DiscoverySettingsCard() {
  const { t } = useTranslation()
  const { data: settings } = useDiscoverySettings()
  const { data: providers = [] } = useDiscoveryProviders()
  const update = useUpdateDiscoverySettings()
  // Edits are kept apart from the saved settings, so the form shows the saved
  // values until the user changes something.
  const [urlDraft, setUrlDraft] = useState<string | null>(null)
  const [enabledDraft, setEnabledDraft] = useState<string[] | null>(null)
  const loaded = !!settings
  const searxngUrl = urlDraft ?? settings?.searxng_url ?? ''
  const enabled = enabledDraft ?? settings?.enabled_providers ?? []

  const toggle = (name: string, checked: boolean) => {
    setEnabledDraft(
      checked ? Array.from(new Set([...enabled, name])) : enabled.filter((item) => item !== name)
    )
  }

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>{t('discovery.settingsTitle')}</CardTitle>
        <CardDescription>{t('discovery.settingsDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1">
          <Label htmlFor="discovery-searxng-url">{t('discovery.searxngUrlLabel')}</Label>
          <Input
            id="discovery-searxng-url"
            type="url"
            placeholder="http://localhost:8888"
            value={searxngUrl}
            onChange={(event) => setUrlDraft(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">{t('discovery.searxngUrlHint')}</p>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t('discovery.enabledProvidersLabel')}</legend>
          {providers.map((provider) => (
            <div key={provider.name} className="flex items-start gap-2">
              <Checkbox
                id={`discovery-enabled-${provider.name}`}
                checked={enabled.includes(provider.name)}
                onCheckedChange={(checked) => toggle(provider.name, checked === true)}
              />
              <div className="space-y-0.5">
                <Label htmlFor={`discovery-enabled-${provider.name}`}>{provider.label}</Label>
                <p className="text-xs text-muted-foreground">{provider.description}</p>
              </div>
            </div>
          ))}
        </fieldset>

        <div className="flex justify-end">
          <Button
            onClick={() =>
              update.mutate(
                { searxng_url: searxngUrl.trim(), enabled_providers: enabled },
                {
                  onSuccess: () => {
                    setUrlDraft(null)
                    setEnabledDraft(null)
                  },
                }
              )
            }
            disabled={!loaded || update.isPending}
          >
            {update.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
