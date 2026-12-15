import apiClient from './client'

/**
 * Timed transcripts and original media of audio/video sources
 * (`api/routers/source_media.py`).
 *
 * Mirrors the API's `SourceTimingResponse`; switch to
 * `ApiResponse<'SourceTimingResponse'>` once `generated.ts` is regenerated.
 */
export interface SourceTimingSegment {
  start: number
  end: number
  text: string
  /** Who spoke, when the speech-to-text provider labels speakers. */
  speaker?: string | null
}

export interface SourceTiming {
  source_id: string
  kind: 'audio' | 'video' | 'youtube' | null
  media_url: string | null
  segments: SourceTimingSegment[]
  /** Second at which the asked-for passage starts, when found. */
  timestamp: number | null
  /** Who was speaking then, when known. */
  speaker?: string | null
}

export const sourceMediaApi = {
  /** Timed segments; with `range` (code-point offsets into the full text), also its timestamp. */
  getTiming: async (sourceId: string, range?: { start: number; end: number } | null) => {
    const params = range ? { start: range.start, end: range.end } : undefined
    const response = await apiClient.get<SourceTiming>(`/sources/${sourceId}/timing`, { params })
    return response.data
  },

  /** The uploaded audio/video file, as a blob (the API needs the auth header). */
  getMediaBlob: async (sourceId: string, signal?: AbortSignal) => {
    const response = await apiClient.get<Blob>(`/sources/${sourceId}/media`, {
      responseType: 'blob',
      timeout: 0,
      signal,
    })
    return response.data
  },
}
