'use client'

import { Volume2, VolumeX } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useVoiceStore } from '@/lib/stores/voice-store'
import { useTranslation } from '@/lib/hooks/use-translation'
import { speechPlayer } from '@/lib/voice/speech-player'

/** Switch reading every new answer aloud on or off (kept in this browser). */
export function AutoReadToggle() {
  const { t } = useTranslation()
  const autoRead = useVoiceStore((s) => s.autoRead)
  const hydrated = useVoiceStore((s) => s.hasHydrated)
  const setAutoRead = useVoiceStore((s) => s.setAutoRead)
  const on = hydrated && autoRead
  const label = on ? t('voice.reply.autoReadOn') : t('voice.reply.autoReadOff')
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className="h-7 gap-1 px-2 text-xs"
      aria-pressed={on}
      title={label}
      onClick={() => {
        if (on) speechPlayer.stop()
        setAutoRead(!on)
      }}
    >
      {on ? <Volume2 className="h-3.5 w-3.5 text-teal" /> : <VolumeX className="h-3.5 w-3.5" />}
      <span>{t('voice.reply.autoRead')}</span>
    </Button>
  )
}
