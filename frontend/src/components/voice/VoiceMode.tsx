'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { AudioLines, Loader2, Mic, PhoneOff, Square } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { voiceApi } from '@/lib/api/voice'
import { microphoneErrorMessage, speakText, useVoiceStatus } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { type ConversationPhase, VoiceConversation } from '@/lib/voice/conversation'
import { isRecordingSupported, openMicrophone, recordClip, stopStream } from '@/lib/voice/recorder'
import { speechPlayer } from '@/lib/voice/speech-player'
import { MicLevelMonitor } from '@/lib/voice/vad'
import type { ReplyRef } from './use-auto-read'

interface VoiceModeProps {
  /** Send a question the normal way; resolves false when sending failed. */
  onAsk: (question: string) => Promise<boolean>
  /** The newest answer (updated while it streams). */
  lastReply: ReplyRef | null
  isStreaming: boolean
  /** Called when voice mode turns itself off or the user ends it. */
  onEnd: () => void
}

const PHASE_KEYS: Record<ConversationPhase, string> = {
  off: 'voice.mode.off',
  starting: 'voice.mode.starting',
  listening: 'voice.mode.listening',
  hearing: 'voice.mode.hearing',
  transcribing: 'voice.mode.transcribing',
  thinking: 'voice.mode.thinking',
  speaking: 'voice.mode.speaking',
  error: 'voice.mode.error',
}

/**
 * Hands-free conversation: listens, sends what was said, reads the answer
 * aloud and listens again. Talking over an answer stops it (barge-in).
 */
export function VoiceMode({ onAsk, lastReply, isStreaming, onEnd }: VoiceModeProps) {
  const { t } = useTranslation()
  const { data: status } = useVoiceStatus()
  const [phase, setPhase] = useState<ConversationPhase>('off')
  const [heard, setHeard] = useState('')
  const conversationRef = useRef<VoiceConversation<MediaStream> | null>(null)
  const lastReplyRef = useRef(lastReply)
  const pending = useRef<{
    resolve: (reply: string | null) => void
    baseline: string | null
    sawStreaming: boolean
  } | null>(null)
  const onAskRef = useRef(onAsk)
  const onEndRef = useRef(onEnd)

  useEffect(() => {
    onAskRef.current = onAsk
    onEndRef.current = onEnd
  }, [onAsk, onEnd])

  // Resolve the waiting question once its answer has finished streaming.
  useEffect(() => {
    lastReplyRef.current = lastReply
    const waiting = pending.current
    if (!waiting) return
    if (isStreaming) {
      waiting.sawStreaming = true
      return
    }
    const answered =
      !!lastReply && lastReply.id !== waiting.baseline && !!lastReply.content.trim()
    if (answered) {
      pending.current = null
      waiting.resolve(lastReply.content)
    } else if (waiting.sawStreaming) {
      // The answer ended without anything to say (failed or stopped).
      pending.current = null
      waiting.resolve(null)
    }
  }, [lastReply, isStreaming])

  const ask = useCallback(
    (question: string) =>
      new Promise<string | null>((resolve) => {
        pending.current = {
          resolve,
          baseline: lastReplyRef.current?.id ?? null,
          sawStreaming: false,
        }
        void onAskRef.current(question).then((sent) => {
          if (!sent && pending.current?.resolve === resolve) {
            pending.current = null
            resolve(null)
          }
        })
      }),
    [],
  )

  useEffect(() => {
    if (!isRecordingSupported()) {
      toast.error(t('voice.errors.unsupported'))
      onEndRef.current()
      return
    }
    const maxSeconds = status?.limits.clip_max_seconds ?? 120
    const conversation = new VoiceConversation<MediaStream>(
      {
        openMic: openMicrophone,
        closeMic: stopStream,
        monitorLevel: (stream, onLevel) => {
          const monitor = new MicLevelMonitor(stream, onLevel)
          monitor.start()
          return () => monitor.stop()
        },
        startClip: (stream) => {
          const clip = recordClip(stream, maxSeconds)
          return { stop: () => clip.stop(), cancel: () => void clip.stop() }
        },
        transcribe: async (audio) => (await voiceApi.transcribe(audio, null)).text,
        ask,
        speak: (reply) => speakText('voice-mode', reply),
        stopSpeaking: () => speechPlayer.stop(),
        onPhase: setPhase,
        onTranscript: setHeard,
        onError: (error) => toast.error(microphoneErrorMessage(error, t)),
      },
      { maxUtteranceMs: Math.max(5, maxSeconds - 5) * 1000 },
    )
    conversationRef.current = conversation
    void conversation.start()
    return () => {
      conversation.stop()
      pending.current = null
    }
    // Started once per mount; limits only matter at start.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (phase === 'error') onEndRef.current()
  }, [phase])

  const busy = phase === 'transcribing' || phase === 'thinking' || phase === 'starting'
  const live = phase === 'listening' || phase === 'hearing'

  return (
    <div
      className="flex items-center gap-2 rounded-md border bg-teal-tint px-3 py-2"
      role="status"
      aria-live="polite"
    >
      <span className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-card">
        {busy ? (
          <Loader2 className="h-4 w-4 animate-spin text-teal" />
        ) : phase === 'speaking' ? (
          <AudioLines className="h-4 w-4 text-teal" />
        ) : (
          <Mic className={`h-4 w-4 text-teal ${phase === 'hearing' ? 'animate-pulse' : ''}`} />
        )}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{t(PHASE_KEYS[phase])}</p>
        {heard && !live && (
          <p className="truncate text-xs text-muted-foreground" title={heard}>
            “{heard}”
          </p>
        )}
        {live && <p className="text-xs text-muted-foreground">{t('voice.mode.hint')}</p>}
      </div>
      {phase === 'speaking' && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-8"
          onClick={() => conversationRef.current?.interrupt()}
        >
          <Square className="h-3.5 w-3.5 fill-current" />
          <span className="hidden sm:inline">{t('voice.reply.stop')}</span>
        </Button>
      )}
      <Button
        type="button"
        size="sm"
        variant="outline"
        className="h-8"
        onClick={() => {
          conversationRef.current?.stop()
          onEndRef.current()
        }}
        aria-label={t('voice.mode.end')}
      >
        <PhoneOff className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">{t('voice.mode.end')}</span>
      </Button>
    </div>
  )
}

/** The button that starts voice mode. */
export function VoiceModeButton({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  const { t } = useTranslation()
  return (
    <Button
      type="button"
      size="icon"
      variant="outline"
      className="h-[40px] w-[40px] flex-shrink-0"
      onClick={onClick}
      disabled={disabled}
      aria-label={t('voice.mode.start')}
      title={t('voice.mode.start')}
    >
      <AudioLines className="h-4 w-4" />
    </Button>
  )
}
