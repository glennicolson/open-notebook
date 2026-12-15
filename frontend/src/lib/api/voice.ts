import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'
import { extensionFor } from '@/lib/voice/recorder'

export type VoiceStatus = ApiResponse<'VoiceStatusResponse'>
export type VoiceLimits = ApiResponse<'VoiceLimitsResponse'>
export type VoiceSettings = ApiResponse<'VoiceSettingsResponse'>
export type VoiceSettingsInput = ApiRequest<'VoiceSettingsBody'>
export type VoiceOption = ApiResponse<'VoiceOption'>
export type Transcription = ApiResponse<'TranscribeResponse'>
export type Recording = ApiResponse<'RecordingResponse'>
export type RecordingKind = 'meeting' | 'note'
export type HostLine = ApiResponse<'HostLineResponse'>

function audioFile(blob: Blob, name: string): File {
  if (blob instanceof File && blob.name) return blob
  const type = blob.type || 'audio/webm'
  return new File([blob], `${name}.${extensionFor(type)}`, { type })
}

/**
 * A spoken reply comes back as audio, so an error body arrives as a Blob
 * too; read it so the user sees the API's message.
 */
async function rethrowBlobError(error: unknown): Promise<never> {
  const err = error as { response?: { data?: unknown } }
  const data = err?.response?.data
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      const parsed = JSON.parse(await data.text()) as { detail?: unknown }
      if (err.response) err.response.data = parsed
    } catch {
      // not JSON: keep the original error
    }
  }
  throw error
}

export const voiceApi = {
  status: async () => (await apiClient.get<VoiceStatus>('/voice/status')).data,

  getSettings: async () => (await apiClient.get<VoiceSettings>('/voice/settings')).data,

  updateSettings: async (body: VoiceSettingsInput) =>
    (await apiClient.put<VoiceSettings>('/voice/settings', body)).data,

  voices: async () => (await apiClient.get<VoiceOption[]>('/voice/voices')).data,

  transcribe: async (audio: Blob, language?: string | null, signal?: AbortSignal) => {
    const form = new FormData()
    form.append('audio', audioFile(audio, 'dictation'))
    if (language) form.append('language', language)
    const response = await apiClient.post<Transcription>('/voice/transcribe', form, { signal })
    return response.data
  },

  speak: async (text: string, voice?: string | null, signal?: AbortSignal): Promise<Blob> => {
    try {
      const response = await apiClient.post<Blob>(
        '/voice/speak',
        { text, voice: voice || null },
        { responseType: 'blob', signal },
      )
      return response.data
    } catch (error) {
      return rethrowBlobError(error)
    }
  },

  listRecordings: async (notebookId?: string) =>
    (
      await apiClient.get<Recording[]>('/voice/recordings', {
        params: notebookId ? { notebook_id: notebookId } : undefined,
      })
    ).data,

  getRecording: async (id: string) =>
    (await apiClient.get<Recording>(`/voice/recordings/${encodeURIComponent(id)}`)).data,

  startRecording: async (body: ApiRequest<'RecordingCreate'>) =>
    (await apiClient.post<Recording>('/voice/recordings', body)).data,

  uploadPart: async (
    id: string,
    index: number,
    blob: Blob,
    startSeconds: number,
    durationSeconds: number,
  ) => {
    const form = new FormData()
    form.append('audio', audioFile(blob, `part-${index}`))
    form.append('start_seconds', String(Math.max(0, startSeconds)))
    form.append('duration_seconds', String(Math.max(0, durationSeconds)))
    return (
      await apiClient.put<Recording>(
        `/voice/recordings/${encodeURIComponent(id)}/parts/${index}`,
        form,
      )
    ).data
  },

  finishRecording: async (id: string, durationSeconds?: number) =>
    (
      await apiClient.post<Recording>(`/voice/recordings/${encodeURIComponent(id)}/finish`, {
        duration_seconds: durationSeconds ?? null,
      })
    ).data,

  uploadRecording: async (
    file: File,
    notebookId: string,
    options: { title?: string; kind?: RecordingKind; language?: string | null } = {},
    onProgress?: (fraction: number) => void,
  ) => {
    const form = new FormData()
    form.append('file', file)
    form.append('notebook_id', notebookId)
    form.append('title', options.title ?? '')
    form.append('kind', options.kind ?? 'meeting')
    if (options.language) form.append('language', options.language)
    return (
      await apiClient.post<Recording>('/voice/recordings/upload', form, {
        onUploadProgress: (event) => {
          if (onProgress && event.total) onProgress(event.loaded / event.total)
        },
      })
    ).data
  },

  retryRecording: async (id: string) =>
    (await apiClient.post<Recording>(`/voice/recordings/${encodeURIComponent(id)}/retry`)).data,

  deleteRecording: async (id: string) => {
    await apiClient.delete(`/voice/recordings/${encodeURIComponent(id)}`)
  },

  askHosts: async (episodeId: string, question: string, language?: string | null) =>
    (
      await apiClient.post<ApiResponse<'AskHostsResponse'>>(
        `/voice/podcasts/${encodeURIComponent(episodeId)}/ask`,
        { question, language: language || null },
      )
    ).data,

  speakAsHost: async (episodeId: string, speaker: string, text: string, signal?: AbortSignal) => {
    try {
      const response = await apiClient.post<Blob>(
        `/voice/podcasts/${encodeURIComponent(episodeId)}/speak`,
        { speaker, text },
        { responseType: 'blob', signal },
      )
      return response.data
    } catch (error) {
      return rethrowBlobError(error)
    }
  },
}
