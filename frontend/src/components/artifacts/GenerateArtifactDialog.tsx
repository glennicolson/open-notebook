'use client'

import { useState } from 'react'
import Link from 'next/link'
import { AlertTriangle, Info } from 'lucide-react'

import { ModelSelector } from '@/components/common/ModelSelector'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import {
  useGenerateArtifact,
  useGenerateFromUpload,
  useOutputCapabilities,
  useOutputSettings,
} from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Artifact, ArtifactOptions, ArtifactType } from '@/lib/types/artifacts'
import {
  ACCEPTED_EXTENSIONS,
  IMAGE_QUALITIES,
  IMAGE_SIZES,
  MAX_UPLOAD_BYTES,
  type ImageQuality,
  type ImageSize,
  type VideoFormat,
} from './output-options'

const FILE_RENDERERS = ['analysis', 'file_edit']

const isImageSize = (value?: string): value is ImageSize => IMAGE_SIZES.some(size => size.value === value)
const isImageQuality = (value?: string): value is ImageQuality =>
  IMAGE_QUALITIES.some(quality => quality.value === value)

interface GenerateArtifactDialogProps {
  /** The type to generate; the dialog is open while this is set. */
  type: ArtifactType | null
  notebookId: string
  sources: Array<{ id: string; title: string | null }>
  onClose: () => void
  onQueued?: (artifact: Artifact) => void
}

/** A warning in the clay "warn" colour, with an optional link to where it is fixed. */
function Notice({ children, href, linkText, tone = 'warn' }: {
  children: React.ReactNode
  href?: string
  linkText?: string
  tone?: 'warn' | 'info'
}) {
  const Icon = tone === 'warn' ? AlertTriangle : Info
  return (
    <Alert className={tone === 'warn' ? 'border-warn/30 bg-warn-tint' : undefined}>
      <Icon className={tone === 'warn' ? 'size-4 text-warn' : 'size-4'} />
      <AlertDescription className={tone === 'warn' ? 'text-warn' : undefined}>
        <span>{children}</span>
        {href && linkText && (
          <Link href={href} className="mt-1 block font-medium underline underline-offset-2">
            {linkText}
          </Link>
        )}
      </AlertDescription>
    </Alert>
  )
}

/** Pick the sources and add a request, then queue the artifact. */
export function GenerateArtifactDialog({ type, notebookId, sources, onClose, onQueued }: GenerateArtifactDialogProps) {
  const { t } = useTranslation()
  const generate = useGenerateArtifact()
  const generateFromUpload = useGenerateFromUpload()
  const renderer = type?.renderer ?? ''
  const usesImages = renderer === 'comic' || renderer === 'infographic'
  const needsCapabilities = usesImages || renderer === 'video' || renderer === 'analysis'
  const { data: capabilities } = useOutputCapabilities(!!type && needsCapabilities)
  const { data: outputSettings } = useOutputSettings()

  // Sources the user switched off; everything else is included.
  const [excluded, setExcluded] = useState<Set<string>>(new Set())
  const [instructions, setInstructions] = useState('')
  // Options; null means "not changed", so the saved default shows.
  const [imageSize, setImageSize] = useState<ImageSize | null>(null)
  const [imageQuality, setImageQuality] = useState<ImageQuality | null>(null)
  const [illustrate, setIllustrate] = useState(true)
  const [videoFormat, setVideoFormat] = useState<VideoFormat>('explainer')
  const [voice, setVoice] = useState('')
  const [ttsModelId, setTtsModelId] = useState('')
  const [inputMode, setInputMode] = useState<'source' | 'upload'>('source')
  const [inputSourceId, setInputSourceId] = useState('')
  const [file, setFile] = useState<File | null>(null)

  const selected = sources.filter(source => !excluded.has(source.id))
  const isFileRenderer = FILE_RENDERERS.includes(renderer)
  const accepted = ACCEPTED_EXTENSIONS[renderer] ?? []
  const acceptedText = accepted.join(', ')
  const savedSize = outputSettings?.image_size
  const savedQuality = outputSettings?.image_quality
  const shownSize: ImageSize = imageSize ?? (isImageSize(savedSize) ? savedSize : '1024x1024')
  const shownQuality: ImageQuality = imageQuality ?? (isImageQuality(savedQuality) ? savedQuality : 'auto')

  const fileError = (() => {
    if (!file) return null
    const name = file.name.toLowerCase()
    if (accepted.length > 0 && !accepted.some(extension => name.endsWith(extension))) {
      return t('outputs.generate.fileWrongType', { types: acceptedText })
    }
    if (file.size > MAX_UPLOAD_BYTES) return t('outputs.generate.fileTooLarge')
    return null
  })()

  // Missing prerequisites. Unknown capabilities (still loading, or failed)
  // don't block: the API refuses with a clear message anyway.
  const noImageModel = usesImages && capabilities?.image_model === false
  const noTtsModel = renderer === 'video' && capabilities?.tts_model === false && !ttsModelId
  const sandboxOff = renderer === 'analysis' && capabilities?.sandbox_enabled === false
  const blocked = (renderer === 'comic' && noImageModel) || noTtsModel || sandboxOff

  const ready = (() => {
    if (blocked) return false
    if (isFileRenderer) {
      if (!instructions.trim()) return false
      return inputMode === 'upload' ? !!file && !fileError : !!inputSourceId
    }
    return selected.length > 0
  })()

  const close = () => {
    setExcluded(new Set())
    setInstructions('')
    setImageSize(null)
    setImageQuality(null)
    setIllustrate(true)
    setVideoFormat('explainer')
    setVoice('')
    setTtsModelId('')
    setInputMode('source')
    setInputSourceId('')
    setFile(null)
    onClose()
  }
  const toggle = (id: string, include: boolean) =>
    setExcluded(previous => {
      const next = new Set(previous)
      if (include) next.delete(id)
      else next.add(id)
      return next
    })

  const buildOptions = (): ArtifactOptions | undefined => {
    if (renderer === 'comic') return { image_size: shownSize, image_quality: shownQuality }
    if (renderer === 'infographic') {
      const draw = illustrate && !noImageModel
      return draw ? { illustrate: true, image_size: shownSize, image_quality: shownQuality } : { illustrate: false }
    }
    if (renderer === 'video') {
      return {
        format: videoFormat,
        ...(voice.trim() ? { voice: voice.trim() } : {}),
        ...(ttsModelId ? { tts_model_id: ttsModelId } : {}),
      }
    }
    return undefined
  }

  const onSuccess = (artifact: Artifact) => {
    onQueued?.(artifact)
    close()
  }

  const submit = () => {
    if (!type || !ready) return
    if (isFileRenderer && inputMode === 'upload' && file) {
      generateFromUpload.mutate(
        { notebook_id: notebookId, type_id: type.id, instructions: instructions.trim(), file },
        { onSuccess }
      )
      return
    }
    if (isFileRenderer) {
      generate.mutate(
        {
          notebook_id: notebookId,
          type_id: type.id,
          instructions: instructions.trim(),
          options: { input_source_id: inputSourceId },
        },
        { onSuccess }
      )
      return
    }
    const options = buildOptions()
    generate.mutate(
      {
        notebook_id: notebookId,
        type_id: type.id,
        source_ids: selected.map(source => source.id),
        instructions: instructions.trim() || undefined,
        ...(options ? { options } : {}),
      },
      { onSuccess }
    )
  }

  const imageOptions = (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="space-y-2">
        <Label htmlFor="artifact-image-size">{t('outputs.generate.imageSize')}</Label>
        <Select value={shownSize} onValueChange={value => setImageSize(value as ImageSize)}>
          <SelectTrigger id="artifact-image-size" className="w-full">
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
        <Label htmlFor="artifact-image-quality">{t('outputs.generate.imageQuality')}</Label>
        <Select value={shownQuality} onValueChange={value => setImageQuality(value as ImageQuality)}>
          <SelectTrigger id="artifact-image-quality" className="w-full">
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
  )

  const rendererOptions = (() => {
    if (renderer === 'comic') {
      return noImageModel ? (
        <Notice href="/settings/models" linkText={t('outputs.generate.openModels')}>
          {t('outputs.generate.noImageModelComic')}
        </Notice>
      ) : (
        imageOptions
      )
    }
    if (renderer === 'infographic') {
      if (noImageModel) {
        return <Notice tone="info">{t('outputs.generate.noImageModelInfographic')}</Notice>
      }
      return (
        <div className="space-y-3">
          <label className="flex cursor-pointer items-start gap-3">
            <Checkbox
              className="mt-0.5"
              checked={illustrate}
              onCheckedChange={checked => setIllustrate(checked === true)}
              aria-label={t('outputs.generate.illustrate')}
            />
            <span>
              <span className="block text-sm font-medium">{t('outputs.generate.illustrate')}</span>
              <span className="block text-xs text-muted-foreground">{t('outputs.generate.illustrateHint')}</span>
            </span>
          </label>
          {illustrate && imageOptions}
        </div>
      )
    }
    if (renderer === 'video') {
      return (
        <div className="space-y-3">
          <div className="space-y-2">
            <Label htmlFor="artifact-video-format">{t('outputs.generate.videoFormat')}</Label>
            <Select value={videoFormat} onValueChange={value => setVideoFormat(value as VideoFormat)}>
              <SelectTrigger id="artifact-video-format" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="explainer">{t('outputs.generate.formatExplainer')}</SelectItem>
                <SelectItem value="short">{t('outputs.generate.formatShort')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="artifact-voice">{t('outputs.generate.voice')}</Label>
              <Input
                id="artifact-voice"
                value={voice}
                maxLength={100}
                onChange={event => setVoice(event.target.value)}
                placeholder={t('outputs.generate.voicePlaceholder')}
              />
              <p className="text-xs text-muted-foreground">{t('outputs.generate.voiceHint')}</p>
            </div>
            <ModelSelector
              label={t('outputs.generate.ttsModel')}
              modelType="text_to_speech"
              value={ttsModelId}
              onChange={setTtsModelId}
              placeholder={t('outputs.generate.ttsModelDefault')}
            />
          </div>
          {noTtsModel && (
            <Notice href="/settings/models" linkText={t('outputs.generate.openModels')}>
              {t('outputs.generate.noTtsModel')}
            </Notice>
          )}
        </div>
      )
    }
    return null
  })()

  const fileInput = isFileRenderer && (
    <div className="space-y-4">
      {sandboxOff && (
        <Notice href="/settings#studio-outputs" linkText={t('outputs.generate.openSettings')}>
          {t('outputs.generate.sandboxOff')}
        </Notice>
      )}
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">{t('outputs.generate.inputLabel')}</legend>
        <RadioGroup
          value={inputMode}
          onValueChange={value => setInputMode(value as 'source' | 'upload')}
          className="flex flex-wrap gap-4"
        >
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <RadioGroupItem value="source" aria-label={t('outputs.generate.inputSource')} />
            {t('outputs.generate.inputSource')}
          </label>
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <RadioGroupItem value="upload" aria-label={t('outputs.generate.inputUpload')} />
            {t('outputs.generate.inputUpload')}
          </label>
        </RadioGroup>
        {inputMode === 'source' ? (
          <div className="space-y-1">
            {sources.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('artifacts.noSources')}</p>
            ) : (
              <Select value={inputSourceId} onValueChange={setInputSourceId}>
                <SelectTrigger className="w-full" aria-label={t('outputs.generate.chooseSource')}>
                  <SelectValue placeholder={t('outputs.generate.chooseSource')} />
                </SelectTrigger>
                <SelectContent>
                  {sources.map(source => (
                    <SelectItem key={source.id} value={source.id}>
                      {source.title || t('artifacts.untitledSource')}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            <p className="text-xs text-muted-foreground">{t('outputs.generate.sourceHint')}</p>
          </div>
        ) : (
          <div className="space-y-1">
            <Input
              type="file"
              aria-label={t('outputs.generate.inputLabel')}
              accept={accepted.join(',')}
              aria-invalid={!!fileError}
              onChange={event => setFile(event.target.files?.[0] ?? null)}
            />
            {fileError ? (
              <p className="text-xs text-destructive" role="alert">
                {fileError}
              </p>
            ) : (
              <p className="text-xs text-muted-foreground">
                {t('outputs.generate.uploadHint', { types: acceptedText })}
              </p>
            )}
          </div>
        )}
      </fieldset>
      {renderer === 'file_edit' && <Notice tone="info">{t('outputs.generate.fileEditNote')}</Notice>}
    </div>
  )

  const requestLabel =
    renderer === 'analysis'
      ? t('outputs.generate.questionLabel')
      : renderer === 'file_edit'
        ? t('outputs.generate.changeLabel')
        : t('artifacts.instructionsLabel')
  const requestPlaceholder =
    renderer === 'analysis'
      ? t('outputs.generate.questionPlaceholder')
      : renderer === 'file_edit'
        ? t('outputs.generate.changePlaceholder')
        : t('artifacts.instructionsPlaceholder')
  const pending = generate.isPending || generateFromUpload.isPending

  return (
    <Dialog open={!!type} onOpenChange={open => !open && close()}>
      <DialogContent className="max-h-[90vh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('artifacts.generateTitle', { type: type?.title ?? '' })}</DialogTitle>
          <DialogDescription>{type?.description}</DialogDescription>
        </DialogHeader>

        {isFileRenderer ? (
          fileInput
        ) : (
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">
              {t('artifacts.sourcesToUse', { selected: selected.length, total: sources.length })}
            </legend>
            {sources.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('artifacts.noSources')}</p>
            ) : (
              <ul className="max-h-48 space-y-2 overflow-y-auto rounded-md border border-border p-3">
                {sources.map(source => (
                  <li key={source.id}>
                    <label className="flex cursor-pointer items-center gap-2 text-sm">
                      <Checkbox
                        checked={!excluded.has(source.id)}
                        onCheckedChange={checked => toggle(source.id, checked === true)}
                      />
                      <span className="truncate">{source.title || t('artifacts.untitledSource')}</span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        )}

        {rendererOptions && (
          <section className="space-y-2" aria-labelledby="artifact-options-title">
            <h3 id="artifact-options-title" className="text-sm font-medium">
              {t('outputs.generate.options')}
            </h3>
            {rendererOptions}
          </section>
        )}

        <div className="space-y-2">
          <Label htmlFor="artifact-instructions">
            {requestLabel}
            {isFileRenderer && <span className="ml-0.5 text-destructive">*</span>}
          </Label>
          <Textarea
            id="artifact-instructions"
            rows={3}
            maxLength={4000}
            required={isFileRenderer}
            value={instructions}
            onChange={event => setInstructions(event.target.value)}
            placeholder={requestPlaceholder}
          />
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={close}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!ready || pending}>
            {t('artifacts.generate')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
