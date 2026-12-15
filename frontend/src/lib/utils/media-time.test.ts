import { describe, expect, it } from 'vitest'

import { formatTimestamp, mediaKindForPath, youTubeEmbedUrl, youTubeVideoId, youTubeWatchUrl } from './media-time'

describe('formatTimestamp', () => {
  it.each([
    [0, '0:00'],
    [5.9, '0:05'],
    [75.4, '1:15'],
    [754, '12:34'],
    [3600, '1:00:00'],
    [3725, '1:02:05'],
    [-3, '0:00'],
    [Number.NaN, '0:00'],
    [null, '0:00'],
    [undefined, '0:00'],
  ])('%s -> %s', (seconds, expected) => {
    expect(formatTimestamp(seconds as number | null | undefined)).toBe(expected)
  })
})

describe('YouTube links', () => {
  it('reads the video id from the usual URL shapes', () => {
    expect(youTubeVideoId('https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=x')).toBe('dQw4w9WgXcQ')
    expect(youTubeVideoId('https://youtu.be/dQw4w9WgXcQ?t=3')).toBe('dQw4w9WgXcQ')
    expect(youTubeVideoId('https://m.youtube.com/shorts/dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ')
    expect(youTubeVideoId('https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ')
    expect(youTubeVideoId('https://evil.example/watch?v=dQw4w9WgXcQ')).toBeNull()
    expect(youTubeVideoId('https://www.youtube.com/watch?v=short')).toBeNull()
    expect(youTubeVideoId('not a url')).toBeNull()
  })

  it('builds watch and embed URLs at a second', () => {
    expect(youTubeWatchUrl('dQw4w9WgXcQ', 754.8)).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=754s')
    expect(youTubeWatchUrl('dQw4w9WgXcQ', null)).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ')
    expect(youTubeEmbedUrl('dQw4w9WgXcQ', 12)).toBe('https://www.youtube.com/embed/dQw4w9WgXcQ?start=12')
    expect(youTubeEmbedUrl('dQw4w9WgXcQ', 0)).toBe('https://www.youtube.com/embed/dQw4w9WgXcQ')
  })
})

describe('mediaKindForPath', () => {
  it('tells audio from video by extension', () => {
    expect(mediaKindForPath('/uploads/talk.MP3')).toBe('audio')
    expect(mediaKindForPath('/uploads/clip.mp4')).toBe('video')
    expect(mediaKindForPath('/uploads/report.pdf')).toBeNull()
    expect(mediaKindForPath(null)).toBeNull()
  })
})
