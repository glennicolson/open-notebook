'use client'

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { voiceApi, type Recording, type VoiceSettingsInput } from '@/lib/api/voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import {
  isRecordingSupported,
  openMicrophone,
  recordClip,
  stopStream,
} from '@/lib/voice/recorder'
import { speechPlayer } from '@/lib/voice/speech-player'
import { splitForSpeech, toSpeakableText } from '@/lib/voice/speech-text'

export const VOICE_KEYS = {
  status: ['voice', 'status'] as const,
  settings: ['voice', 'settings'] as const,
  voices: ['voice', 'voices'] as const,
  recordings: (notebookId?: string) => ['voice', 'recordings', notebookId ?? 'all'] as const,
  recording: (id: string) => ['voice', 'recording', id] as const,
}

export function useVoiceStatus() {
  return useQuery({
    queryKey: VOICE_KEYS.status,
    queryFn: voiceApi.status,
    staleTime: 60 * 1000,
  })
}

export function useVoiceSettings() {
  return useQuery({ queryKey: VOICE_KEYS.settings, queryFn: voiceApi.getSettings })
}

export function useVoices(enabled: boolean) {
  return useQuery({
    queryKey: VOICE_KEYS.voices,
    queryFn: voiceApi.voices,
    enabled,
    staleTime: 10 * 60 * 1000,
  })
}

export function useUpdateVoiceSettings() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: (body: VoiceSettingsInput) => voiceApi.updateSettings(body),
    onSuccess: (data) => {
      queryClient.setQueryData(VOICE_KEYS.settings, data)
      toast.success(t('voice.settings.saved'))
    },
    onError: (error) => toast.error(getApiErrorMessage(error, t)),
  })
}

/** The app-wide speech player's state, for speaker buttons. */
export function useSpeechPlayer() {
  return useSyncExternalStore(speechPlayer.subscribe, speechPlayer.getSnapshot, speechPlayer.getSnapshot)
}

/** Read Markdown text aloud with the configured voice. */
export async function speakText(owner: string, markdown: string): Promise<boolean> {
  const pieces = splitForSpeech(toSpeakableText(markdown))
  return speechPlayer.speak(owner, pieces, (text, signal) => voiceApi.speak(text, null, signal))
}

/** Speak / stop for one piece of text; errors become a toast. */
export function useSpeak(owner: string) {
  const { t } = useTranslation()
  const player = useSpeechPlayer()
  const speaking = player.owner === owner && player.state !== 'idle'
  const loading = speaking && player.state === 'loading'

  const toggle = useCallback(
    async (markdown: string) => {
      if (speechPlayer.isSpeaking(owner)) {
        speechPlayer.stop()
        return
      }
      try {
        await speakText(owner, markdown)
      } catch (error) {
        toast.error(getApiErrorMessage(error, t, 'voice.errors.speakFailed'))
      }
    },
    [owner, t],
  )
  return { speaking, loading, toggle }
}

export type DictationState = 'idle' | 'recording' | 'transcribing'

/** Explain a microphone failure in the user's language. */
export function microphoneErrorMessage(error: unknown, t: (key: string) => string): string {
  const name = (error as { name?: string })?.name
  if (name === 'NotAllowedError' || name === 'SecurityError') return t('voice.errors.micDenied')
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return t('voice.errors.noMic')
  if (name === 'NotReadableError') return t('voice.errors.micBusy')
  return getApiErrorMessage(error, t, 'voice.errors.transcribeFailed')
}

/**
 * Dictation: record a clip, send it to the speech-to-text model, hand the
 * text to `onText`. Recording stops at the server's clip limit.
 */
export function useDictation(onText: (text: string) => void) {
  const { t } = useTranslation()
  const { data: status } = useVoiceStatus()
  const [state, setState] = useState<DictationState>('idle')
  const [seconds, setSeconds] = useState(0)
  const streamRef = useRef<MediaStream | null>(null)
  const clipRef = useRef<ReturnType<typeof recordClip> | null>(null)
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const onTextRef = useRef(onText)
  useEffect(() => {
    onTextRef.current = onText
  }, [onText])

  const cleanup = useCallback(() => {
    if (timerRef.current) clearInterval(timerRef.current)
    timerRef.current = null
    stopStream(streamRef.current)
    streamRef.current = null
    clipRef.current = null
  }, [])

  useEffect(() => cleanup, [cleanup])

  const transcribe = useCallback(
    async (blob: Blob | null) => {
      cleanup()
      if (!blob || blob.size === 0) {
        setState('idle')
        return
      }
      setState('transcribing')
      try {
        const result = await voiceApi.transcribe(blob, null)
        const text = result.text.trim()
        if (text) onTextRef.current(text)
        else toast.info(t('voice.dictation.nothingHeard'))
      } catch (error) {
        toast.error(getApiErrorMessage(error, t, 'voice.errors.transcribeFailed'))
      } finally {
        setState('idle')
      }
    },
    [cleanup, t],
  )

  const start = useCallback(async () => {
    if (state !== 'idle') return
    if (!isRecordingSupported()) {
      toast.error(t('voice.errors.unsupported'))
      return
    }
    if (status && !status.stt) {
      toast.error(t('voice.errors.noSttModel'))
      return
    }
    try {
      const stream = await openMicrophone()
      streamRef.current = stream
      const maxSeconds = status?.limits.clip_max_seconds ?? 120
      const clip = recordClip(stream, maxSeconds, {
        onAutoStop: () => {
          toast.info(t('voice.dictation.limitReached'))
        },
      })
      clipRef.current = clip
      void clip.done.then((blob) => {
        // Reached the time limit by itself.
        if (clipRef.current === clip) void transcribe(blob)
      })
      setSeconds(0)
      const startedAt = Date.now()
      timerRef.current = setInterval(() => setSeconds(Math.floor((Date.now() - startedAt) / 1000)), 500)
      setState('recording')
    } catch (error) {
      cleanup()
      setState('idle')
      toast.error(microphoneErrorMessage(error, t))
    }
  }, [state, status, t, transcribe, cleanup])

  const stop = useCallback(async () => {
    const clip = clipRef.current
    if (!clip) return
    clipRef.current = null
    const blob = await clip.stop()
    await transcribe(blob)
  }, [transcribe])

  const cancel = useCallback(() => {
    const clip = clipRef.current
    clipRef.current = null
    void clip?.stop()
    cleanup()
    setState('idle')
  }, [cleanup])

  return { state, seconds, start, stop, cancel, available: status ? !!status.stt : true }
}

export function useRecordings(notebookId?: string) {
  return useQuery({
    queryKey: VOICE_KEYS.recordings(notebookId),
    queryFn: () => voiceApi.listRecordings(notebookId),
    refetchInterval: (query) => {
      const rows = (query.state.data as Recording[] | undefined) ?? []
      return rows.some((r) => r.status === 'queued' || r.status === 'processing') ? 3000 : false
    },
  })
}

export function useRetryRecording() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: (id: string) => voiceApi.retryRecording(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] }),
    onError: (error) => toast.error(getApiErrorMessage(error, t)),
  })
}

export function useDeleteRecording() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  return useMutation({
    mutationFn: (id: string) => voiceApi.deleteRecording(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] }),
    onError: (error) => toast.error(getApiErrorMessage(error, t)),
  })
}
