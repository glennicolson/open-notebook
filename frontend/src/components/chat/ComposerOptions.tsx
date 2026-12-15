'use client'

import { useRef } from 'react'
import { BookLock, Bot, Globe, ImagePlus, X } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { filesToDataUrls } from '@/lib/chat/turn-stream'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import type { ChatTurnOptions, ResponseLength, ResponseStyle } from '@/lib/types/chat-turn'

/** Images per message and size per image, as the server enforces by default. */
export const MAX_CHAT_IMAGES = 4
export const MAX_CHAT_IMAGE_BYTES = 5 * 1024 * 1024
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif']

interface ComposerOptionsProps {
  options: ChatTurnOptions
  onChange: (options: ChatTurnOptions) => void
  disabled?: boolean
  /** Offer web search (off for source chat). */
  allowWeb?: boolean
  /** Offer image attachments. */
  allowImages?: boolean
  /** Offer documents-only mode per message (source chat, which has no notebook settings). */
  allowDocumentsOnly?: boolean
  /** What documents-only is when the message leaves it unset (the chat settings). */
  documentsOnlyDefault?: boolean
  /** Offer switching to agent mode (notebook chat); the agent has its own tools. */
  onAgentMode?: () => void
}

/**
 * Turn images from a file picker, paste or drop into data URLs, within the
 * count and size limits; refused files are named in a toast.
 */
export function useImageAttachments(
  options: ChatTurnOptions,
  onChange: (options: ChatTurnOptions) => void
) {
  const { t } = useTranslation()
  return async (files: File[]) => {
    const current = options.images ?? []
    const accepted: File[] = []
    for (const file of files) {
      if (!IMAGE_TYPES.includes(file.type)) {
        toast.error(t('chatFeatures.composer.imageTypeRefused', { name: file.name }))
      } else if (file.size > MAX_CHAT_IMAGE_BYTES) {
        toast.error(t('chatFeatures.composer.imageTooLarge', { name: file.name, mb: 5 }))
      } else {
        accepted.push(file)
      }
    }
    const room = MAX_CHAT_IMAGES - current.length
    if (accepted.length > room) {
      toast.error(t('chatFeatures.composer.tooManyImages', { max: MAX_CHAT_IMAGES }))
    }
    const urls = await filesToDataUrls(accepted.slice(0, Math.max(0, room)))
    if (urls.length) onChange({ ...options, images: [...current, ...urls] })
  }
}

/** Per-message controls under the chat input (ADR-031). */
export function ComposerOptions({
  options,
  onChange,
  disabled = false,
  allowWeb = true,
  allowImages = true,
  allowDocumentsOnly = false,
  documentsOnlyDefault = false,
  onAgentMode,
}: ComposerOptionsProps) {
  const { t } = useTranslation()
  const fileInput = useRef<HTMLInputElement>(null)
  const attach = useImageAttachments(options, onChange)
  const images = options.images ?? []
  const documentsOnly = options.documents_only ?? documentsOnlyDefault

  return (
    <div className="space-y-2">
      {images.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={t('chatFeatures.composer.attachedImages')}>
          {images.map((url, index) => (
            <li key={`${index}-${url.length}`} className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element -- data URL preview */}
              <img
                src={url}
                alt={t('chatFeatures.composer.imageAlt', { n: index + 1 })}
                className="h-14 w-14 rounded-md border object-cover"
              />
              <button
                type="button"
                className="absolute -right-1.5 -top-1.5 rounded-full border bg-background p-0.5"
                aria-label={t('chatFeatures.composer.removeImage', { n: index + 1 })}
                onClick={() =>
                  onChange({ ...options, images: images.filter((_, i) => i !== index) })
                }
              >
                <X className="h-3 w-3" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={options.response_length ?? 'normal'}
          onValueChange={value => onChange({ ...options, response_length: value as ResponseLength })}
          disabled={disabled}
        >
          <SelectTrigger
            className="h-7 w-auto gap-1 px-2 text-xs"
            aria-label={t('chatFeatures.composer.length')}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="short">{t('chatFeatures.composer.lengthShort')}</SelectItem>
            <SelectItem value="normal">{t('chatFeatures.composer.lengthNormal')}</SelectItem>
            <SelectItem value="long">{t('chatFeatures.composer.lengthLong')}</SelectItem>
          </SelectContent>
        </Select>
        <Select
          value={options.response_style ?? 'plain'}
          onValueChange={value => onChange({ ...options, response_style: value as ResponseStyle })}
          disabled={disabled}
        >
          <SelectTrigger
            className="h-7 w-auto gap-1 px-2 text-xs"
            aria-label={t('chatFeatures.composer.style')}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="plain">{t('chatFeatures.composer.stylePlain')}</SelectItem>
            <SelectItem value="academic">{t('chatFeatures.composer.styleAcademic')}</SelectItem>
            <SelectItem value="eli5">{t('chatFeatures.composer.styleEli5')}</SelectItem>
            <SelectItem value="bullets">{t('chatFeatures.composer.styleBullets')}</SelectItem>
          </SelectContent>
        </Select>
        {allowDocumentsOnly && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className={cn('h-7 gap-1 px-2 text-xs', documentsOnly && 'border-teal bg-teal-tint text-teal')}
            aria-pressed={documentsOnly}
            onClick={() => onChange({ ...options, documents_only: !documentsOnly })}
            disabled={disabled}
            title={t('chatFeatures.notebookSettings.documentsOnlyHint')}
          >
            <BookLock className="h-3.5 w-3.5" aria-hidden />
            {t('chatFeatures.notebookSettings.documentsOnlyOn')}
          </Button>
        )}
        {allowWeb && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className={cn('h-7 gap-1 px-2 text-xs', options.web_search && 'border-teal bg-teal-tint text-teal')}
            aria-pressed={Boolean(options.web_search)}
            onClick={() => onChange({ ...options, web_search: !options.web_search })}
            disabled={disabled}
            title={t('chatFeatures.composer.webSearchHint')}
          >
            <Globe className="h-3.5 w-3.5" aria-hidden />
            {t('chatFeatures.composer.webSearch')}
          </Button>
        )}
        {onAgentMode && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="ml-auto h-7 gap-1 px-2 text-xs"
            onClick={onAgentMode}
            disabled={disabled}
            title={t('chatFeatures.composer.agentModeHint')}
          >
            <Bot className="h-3.5 w-3.5" aria-hidden />
            {t('chatFeatures.composer.agentMode')}
          </Button>
        )}
        {allowImages && (
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 gap-1 px-2 text-xs"
              onClick={() => fileInput.current?.click()}
              disabled={disabled || images.length >= MAX_CHAT_IMAGES}
              title={t('chatFeatures.composer.attachImageHint')}
            >
              <ImagePlus className="h-3.5 w-3.5" aria-hidden />
              {t('chatFeatures.composer.attachImage')}
            </Button>
            <input
              ref={fileInput}
              type="file"
              accept={IMAGE_TYPES.join(',')}
              multiple
              hidden
              data-testid="chat-image-input"
              onChange={event => {
                const files = Array.from(event.target.files ?? [])
                event.target.value = ''
                void attach(files)
              }}
            />
          </>
        )}
      </div>
    </div>
  )
}
