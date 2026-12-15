'use client'

import { useState } from 'react'
import { Image as ImageIcon, Loader2 } from 'lucide-react'

import { ModelSelector } from '@/components/common/ModelSelector'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Label } from '@/components/ui/label'
import { useImageSettings, useUpdateImageSettings } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'

/** How image sources are read: a vision-capable language model, local OCR, or both. */
export function ImageSourcesCard() {
  const { t } = useTranslation()
  const { data: settings } = useImageSettings()
  const update = useUpdateImageSettings()
  // Drafts stay apart from the saved values until the user changes something.
  const [modelDraft, setModelDraft] = useState<string | null>(null)
  const [ocrDraft, setOcrDraft] = useState<boolean | null>(null)
  const model = modelDraft ?? settings?.image_description_model ?? ''
  const localOcr = ocrDraft ?? settings?.image_local_ocr ?? false
  const ocrAvailable = settings?.local_ocr_available ?? false

  const save = () =>
    update.mutate(
      { image_description_model: model, image_local_ocr: localOcr },
      {
        onSuccess: () => {
          setModelDraft(null)
          setOcrDraft(null)
        },
      }
    )

  return (
    <Card id="image-sources">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ImageIcon className="h-5 w-5" />
          {t('sourcesBatch.imageSourcesTitle')}
        </CardTitle>
        <CardDescription>{t('sourcesBatch.imageSourcesDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-sm space-y-1">
          <ModelSelector
            id="image-description-model"
            label={t('sourcesBatch.imageModel')}
            modelType="language"
            value={model}
            onChange={setModelDraft}
            placeholder={t('sourcesBatch.imageModelNone')}
          />
          <p className="text-xs text-muted-foreground">{t('sourcesBatch.imageModelHint')}</p>
          {model && (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto px-0"
              onClick={() => setModelDraft('')}
            >
              {t('sourcesBatch.imageModelClear')}
            </Button>
          )}
        </div>

        <div className="flex items-start gap-2">
          <Checkbox
            id="image-local-ocr"
            checked={localOcr}
            onCheckedChange={(checked) => setOcrDraft(checked === true)}
          />
          <div className="space-y-1">
            <Label htmlFor="image-local-ocr">{t('sourcesBatch.imageLocalOcr')}</Label>
            <p className="text-xs text-muted-foreground">{t('sourcesBatch.imageLocalOcrHint')}</p>
            <Badge variant={ocrAvailable ? 'default' : 'secondary'}>
              {ocrAvailable ? t('sourcesBatch.ocrAvailable') : t('sourcesBatch.ocrUnavailable')}
            </Badge>
          </div>
        </div>

        <div className="flex justify-end">
          <Button onClick={save} disabled={!settings || update.isPending}>
            {update.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
