'use client'

import { Loader2, Mic, Square } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useDictation } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

interface MicButtonProps {
  /** Receives the transcribed text. */
  onText: (text: string) => void
  disabled?: boolean
  className?: string
}

function clock(seconds: number) {
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

/** Dictate into a composer: press to record, press again to transcribe. */
export function MicButton({ onText, disabled, className }: MicButtonProps) {
  const { t } = useTranslation()
  const dictation = useDictation(onText)
  const recording = dictation.state === 'recording'
  const busy = dictation.state === 'transcribing'
  const label = recording
    ? t('voice.dictation.stop')
    : busy
      ? t('voice.dictation.transcribing')
      : t('voice.dictation.start')

  return (
    <Button
      type="button"
      size={recording ? 'default' : 'icon'}
      variant={recording ? 'destructive' : 'outline'}
      className={cn('h-[40px] flex-shrink-0', recording ? 'px-3' : 'w-[40px]', className)}
      onClick={() => (recording ? void dictation.stop() : void dictation.start())}
      disabled={disabled || busy}
      aria-label={label}
      aria-pressed={recording}
      title={dictation.available ? label : t('voice.errors.noSttModel')}
    >
      {busy ? (
        <Loader2 className="h-4 w-4 animate-spin" />
      ) : recording ? (
        <>
          <Square className="h-3.5 w-3.5 fill-current" />
          <span className="tabular-nums text-xs" aria-live="polite">
            {clock(dictation.seconds)}
          </span>
        </>
      ) : (
        <Mic className="h-4 w-4" />
      )}
    </Button>
  )
}
