/** Timestamps of audio/video citations: formatting and YouTube links. */

/** `75.4` → `1:15`, `3725` → `1:02:05`. Invalid or negative input → `0:00`. */
export function formatTimestamp(seconds: number | null | undefined): string {
  const total = typeof seconds === 'number' && Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  const ss = String(secs).padStart(2, '0')
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, '0')}:${ss}`
  return `${minutes}:${ss}`
}

const YOUTUBE_ID = /^[\w-]{11}$/

/** The 11-character video id of a YouTube URL, or null. */
export function youTubeVideoId(url: string | null | undefined): string | null {
  if (!url) return null
  let parsed: URL
  try {
    parsed = new URL(url)
  } catch {
    return null
  }
  const host = parsed.hostname.toLowerCase().replace(/^www\.|^m\./, '')
  let id: string | null = null
  if (host === 'youtu.be') {
    id = parsed.pathname.split('/')[1] ?? null
  } else if (host === 'youtube.com' || host === 'youtube-nocookie.com' || host.endsWith('.youtube.com')) {
    if (parsed.pathname === '/watch') id = parsed.searchParams.get('v')
    else {
      const match = /^\/(?:embed|v|live|shorts)\/([^/?#]+)/.exec(parsed.pathname)
      id = match ? match[1] : null
    }
  }
  return id && YOUTUBE_ID.test(id) ? id : null
}

/** `https://www.youtube.com/watch?v=<id>&t=<s>s`, opening the video at a second. */
export function youTubeWatchUrl(videoId: string, seconds?: number | null): string {
  const base = `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`
  const t = typeof seconds === 'number' && seconds > 0 ? Math.floor(seconds) : 0
  return t > 0 ? `${base}&t=${t}s` : base
}

/** Embed URL starting at a second (`start=` is whole seconds). */
export function youTubeEmbedUrl(videoId: string, seconds?: number | null): string {
  const base = `https://www.youtube.com/embed/${encodeURIComponent(videoId)}`
  const t = typeof seconds === 'number' && seconds > 0 ? Math.floor(seconds) : 0
  return t > 0 ? `${base}?start=${t}` : base
}

const AUDIO_EXT = /\.(mp3|m4a|aac|wav|ogg|oga|opus|flac|weba)$/i
const VIDEO_EXT = /\.(mp4|m4v|mov|webm|mkv|avi|mpeg|mpg)$/i

/** `audio` / `video` for an uploaded media file path, else null. */
export function mediaKindForPath(path: string | null | undefined): 'audio' | 'video' | null {
  if (!path) return null
  if (AUDIO_EXT.test(path)) return 'audio'
  if (VIDEO_EXT.test(path)) return 'video'
  return null
}
