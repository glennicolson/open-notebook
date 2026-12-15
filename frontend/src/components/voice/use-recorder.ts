'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { voiceApi, type Recording, type RecordingKind } from '@/lib/api/voice'
import { useVoiceStatus } from '@/lib/hooks/use-voice'
import {
  isRecordingSupported,
  openMicrophone,
  pickMimeType,
  type RecordedPart,
  SegmentedRecorder,
  stopStream,
} from '@/lib/voice/recorder'
import { UploadQueue, type UploadQueueState } from '@/lib/voice/upload-queue'

export type RecorderState = 'idle' | 'starting' | 'recording' | 'paused' | 'finishing' | 'sent' | 'error'

interface WakeLockLike {
  release(): Promise<void>
}

/**
 * Records a long meeting or lecture into a notebook: the audio is cut into
 * parts that are uploaded while recording continues, so nothing is lost if
 * the tab closes later, and the server can start as soon as it ends.
 */
export function useLongRecorder() {
  const { data: status } = useVoiceStatus()
  const queryClient = useQueryClient()
  const [state, setState] = useState<RecorderState>('idle')
  const [error, setError] = useState<unknown>(null)
  const [elapsed, setElapsed] = useState(0)
  const [uploads, setUploads] = useState<UploadQueueState>({ pending: 0, uploaded: 0, failed: 0, active: false })
  const [recording, setRecording] = useState<Recording | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<SegmentedRecorder | null>(null)
  const queueRef = useRef<UploadQueue<RecordedPart> | null>(null)
  const tickRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const wakeLockRef = useRef<WakeLockLike | null>(null)
  const finishRef = useRef<() => Promise<void>>(async () => undefined)

  const release = useCallback(() => {
    if (tickRef.current) clearInterval(tickRef.current)
    tickRef.current = null
    stopStream(streamRef.current)
    streamRef.current = null
    void wakeLockRef.current?.release().catch(() => undefined)
    wakeLockRef.current = null
  }, [])

  useEffect(() => release, [release])

  // Warn before closing the tab while audio is still being recorded or sent.
  useEffect(() => {
    const busy = state === 'recording' || state === 'paused' || state === 'finishing'
    if (!busy) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [state])

  const start = useCallback(
    async (notebookId: string, title: string, kind: RecordingKind) => {
      if (state !== 'idle' && state !== 'sent' && state !== 'error') return
      setError(null)
      setRecording(null)
      setElapsed(0)
      if (!isRecordingSupported()) {
        setError(new Error('unsupported'))
        setState('error')
        return
      }
      setState('starting')
      try {
        const stream = await openMicrophone()
        streamRef.current = stream
        const mimeType = pickMimeType()
        const created = await voiceApi.startRecording({
          notebook_id: notebookId,
          title,
          kind,
          mime_type: mimeType ?? null,
        })
        setRecording(created)
        const queue = new UploadQueue<RecordedPart>({
          upload: async (part) => {
            await voiceApi.uploadPart(created.id, part.index, part.blob, part.startSeconds, part.durationSeconds)
          },
          onChange: setUploads,
        })
        queueRef.current = queue
        const limits = status?.limits
        const recorder = new SegmentedRecorder(stream, {
          partSeconds: limits?.part_seconds ?? 300,
          maxSeconds: (limits?.recording_max_minutes ?? 240) * 60,
          mimeType,
          onPart: (part) => queue.add(part),
          onAutoStop: () => void finishRef.current(),
        })
        recorderRef.current = recorder
        recorder.start()
        tickRef.current = setInterval(() => setElapsed(recorder.elapsedSeconds), 500)
        const wakeLock = (navigator as unknown as { wakeLock?: { request(type: 'screen'): Promise<WakeLockLike> } }).wakeLock
        wakeLockRef.current = (await wakeLock?.request('screen').catch(() => null)) ?? null
        setState('recording')
      } catch (err) {
        release()
        setError(err)
        setState('error')
      }
    },
    [state, status, release],
  )

  const pause = useCallback(async () => {
    await recorderRef.current?.pause()
    setState('paused')
  }, [])

  const resume = useCallback(() => {
    recorderRef.current?.resume()
    setState('recording')
  }, [])

  const finish = useCallback(async () => {
    const recorder = recorderRef.current
    const queue = queueRef.current
    if (!recorder || !queue || !recording) return
    recorderRef.current = null
    setState('finishing')
    try {
      await recorder.stop()
      const duration = recorder.elapsedSeconds
      setElapsed(duration)
      release()
      await queue.drain()
      const done = await voiceApi.finishRecording(recording.id, duration)
      setRecording(done)
      setState('sent')
      void queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] })
    } catch (err) {
      setError(err)
      setState('error')
      void queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] })
    }
  }, [recording, release, queryClient])

  useEffect(() => {
    finishRef.current = finish
  }, [finish])

  /** Stop and throw the recording away. */
  const discard = useCallback(async () => {
    const id = recording?.id
    await recorderRef.current?.stop()
    recorderRef.current = null
    release()
    await queueRef.current?.drain()
    if (id) await voiceApi.deleteRecording(id).catch(() => undefined)
    setRecording(null)
    setState('idle')
    void queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] })
  }, [recording, release, queryClient])

  const reset = useCallback(() => {
    setRecording(null)
    setError(null)
    setElapsed(0)
    setState('idle')
  }, [])

  return { state, error, elapsed, uploads, recording, start, pause, resume, finish, discard, reset }
}
