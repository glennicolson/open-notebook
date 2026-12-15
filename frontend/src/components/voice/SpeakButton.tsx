'use client'

import { Loader2, Square, Volume2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useSpeak } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'

interface SpeakButtonProps {
  /** Markdown to read aloud. */
  content: string
  /** Unique per message, so only that message's button shows "stop". */
  owner: string
}

/** Read an answer aloud with the configured voice; press again to stop. */
export function SpeakButton({ content, owner }: SpeakButtonProps) {
  const { t } = useTranslation()
  const { speaking, loading, toggle } = useSpeak(owner)
  const label = speaking ? t('voice.reply.stop') : t('voice.reply.listen')
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className="h-7 px-2"
      onClick={() => void toggle(content)}
      aria-label={label}
      aria-pressed={speaking}
      title={label}
    >
      {loading ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
      ) : speaking ? (
        <Square className="h-3.5 w-3.5 fill-current" />
      ) : (
        <Volume2 className="h-3.5 w-3.5" />
      )}
    </Button>
  )
}
