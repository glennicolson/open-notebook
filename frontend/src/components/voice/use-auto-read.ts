'use client'

import { useEffect, useRef } from 'react'

import { speakText } from '@/lib/hooks/use-voice'
import { useVoiceStore } from '@/lib/stores/voice-store'

export interface ReplyRef {
  id: string
  content: string
}

/**
 * When auto-read is on, read each new answer aloud once it has finished
 * streaming. Answers that were already there when the page opened are not
 * read. `suppress` turns it off (voice mode speaks replies itself).
 */
export function useAutoRead(lastReply: ReplyRef | null, isStreaming: boolean, suppress = false) {
  const autoRead = useVoiceStore((s) => s.autoRead && s.hasHydrated)
  const seen = useRef<string | null | undefined>(undefined)

  useEffect(() => {
    // The answer showing when the page opened counts as already read.
    if (seen.current === undefined) {
      seen.current = lastReply?.id ?? null
      return
    }
    if (isStreaming || !lastReply || lastReply.id === seen.current) return
    if (!lastReply.content.trim()) return
    seen.current = lastReply.id
    if (!autoRead || suppress) return
    void speakText(`reply:${lastReply.id}`, lastReply.content).catch(() => undefined)
  }, [lastReply, isStreaming, autoRead, suppress])
}
