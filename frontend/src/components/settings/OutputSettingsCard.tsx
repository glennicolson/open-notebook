'use client'

import { useState } from 'react'
import { AlertTriangle, Check, Hammer, Loader2, Sparkles, X } from 'lucide-react'

import { IMAGE_QUALITIES, IMAGE_SIZES } from '@/components/artifacts/output-options'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import {
  useBuildSandbox,
  useOutputSettings,
  useSandboxStatus,
  useUpdateOutputSettings,
} from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Status row: a label, then a check or a cross with its text. */
function StatusRow({ label, ok, text }: { label: string; ok: boolean; text: string }) {
  return (
    <div className="flex items-center justify-between gap-4 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <span className="flex items-center gap-1.5">
        {ok ? (
          <Check className="size-4 text-fern" aria-hidden="true" />
        ) : (
          <X className="size-4 text-muted-foreground" aria-hidden="true" />
        )}
        {text}
      </span>
    </div>
  )
}

/**
 * Settings → Studio outputs: default image size and quality, and the sandbox
 * that runs AI-written code for data analysis. Each change saves at once.
 */
export function OutputSettingsCard() {
  const { t } = useTranslation()
  const { data: settings } = useOutputSettings()
  const update = useUpdateOutputSettings()
  const { data: sandbox } = useSandboxStatus()
  const build = useBuildSandbox()
  const [confirmEnable, setConfirmEnable] = useState(false)

  if (!settings) return null

  const building = sandbox?.build_status === 'queued' || sandbox?.build_status === 'running'
  const dockerAvailable = !!sandbox?.docker_available

  const setSandbox = (enabled: boolean) => {
    if (enabled) {
      // Turning it on runs code nobody reviewed: ask first.
      setConfirmEnable(true)
      return
    }
    update.mutate({ sandbox_enabled: false })
  }

  return (
    <Card className="mt-6 scroll-mt-6" id="studio-outputs">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Sparkles className="size-4 text-teal" aria-hidden="true" />
          {t('outputs.settings.title')}
        </CardTitle>
        <CardDescription>{t('outputs.settings.desc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="outputs-image-size">{t('outputs.settings.defaultImageSize')}</Label>
            <Select
              value={settings.image_size}
              onValueChange={value => update.mutate({ image_size: value })}
              disabled={update.isPending}
            >
              <SelectTrigger id="outputs-image-size" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {IMAGE_SIZES.map(size => (
                  <SelectItem key={size.value} value={size.value}>
                    {t(size.key)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="outputs-image-quality">{t('outputs.settings.defaultImageQuality')}</Label>
            <Select
              value={settings.image_quality}
              onValueChange={value => update.mutate({ image_quality: value })}
              disabled={update.isPending}
            >
              <SelectTrigger id="outputs-image-quality" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {IMAGE_QUALITIES.map(quality => (
                  <SelectItem key={quality.value} value={quality.value}>
                    {t(quality.key)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        <div className="space-y-3 border-t border-border pt-4">
          <label className="flex cursor-pointer items-start gap-3">
            <Checkbox
              className="mt-0.5"
              checked={settings.sandbox_enabled}
              disabled={update.isPending}
              onCheckedChange={checked => setSandbox(checked === true)}
              aria-label={t('outputs.settings.sandboxLabel')}
            />
            <span>
              <span className="block text-sm font-medium">{t('outputs.settings.sandboxLabel')}</span>
              <span className="block text-xs text-muted-foreground">{t('outputs.settings.sandboxHint')}</span>
            </span>
          </label>

          <Alert className="border-warn/30 bg-warn-tint">
            <AlertTriangle className="size-4 text-warn" />
            <AlertTitle className="text-warn">{t('outputs.settings.sandboxWarningTitle')}</AlertTitle>
            <AlertDescription className="text-warn">{t('outputs.settings.sandboxWarning')}</AlertDescription>
          </Alert>

          {sandbox && (
            <div className="space-y-2 rounded-md border border-border p-3">
              <StatusRow
                label={t('outputs.settings.dockerStatus')}
                ok={dockerAvailable}
                text={dockerAvailable ? t('outputs.settings.dockerReachable') : t('outputs.settings.dockerUnreachable')}
              />
              <StatusRow
                label={t('outputs.settings.imageStatus')}
                ok={sandbox.image_ready}
                text={sandbox.image_ready ? t('outputs.settings.imageReady') : t('outputs.settings.imageMissing')}
              />
              {sandbox.image && <p className="truncate font-mono text-xs text-muted-foreground">{sandbox.image}</p>}

              {building && (
                <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                  {sandbox.build_status === 'queued' ? t('outputs.settings.buildQueued') : t('outputs.settings.building')}
                </p>
              )}
              {sandbox.build_status === 'failed' && (
                <Alert variant="destructive">
                  <AlertTitle>{t('outputs.settings.buildFailed')}</AlertTitle>
                  {sandbox.build_message && (
                    <AlertDescription className="whitespace-pre-wrap break-words font-mono text-xs">
                      {sandbox.build_message}
                    </AlertDescription>
                  )}
                </Alert>
              )}
              {!dockerAvailable && <p className="text-xs text-muted-foreground">{t('outputs.settings.dockerNeeded')}</p>}

              <div className="flex justify-end">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => build.mutate()}
                  disabled={!dockerAvailable || building || build.isPending}
                >
                  {build.isPending || building ? (
                    <Loader2 className="mr-2 size-4 animate-spin" />
                  ) : (
                    <Hammer className="mr-2 size-4" />
                  )}
                  {sandbox.image_ready ? t('outputs.settings.rebuild') : t('outputs.settings.build')}
                </Button>
              </div>
            </div>
          )}
        </div>
      </CardContent>

      <ConfirmDialog
        open={confirmEnable}
        onOpenChange={setConfirmEnable}
        title={t('outputs.settings.confirmTitle')}
        description={t('outputs.settings.confirmDesc')}
        confirmText={t('outputs.settings.confirm')}
        isLoading={update.isPending}
        onConfirm={() =>
          update.mutate({ sandbox_enabled: true }, { onSettled: () => setConfirmEnable(false) })
        }
      />
    </Card>
  )
}
