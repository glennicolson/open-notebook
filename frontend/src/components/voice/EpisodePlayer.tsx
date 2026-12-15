'use client'

import { useRef, useState } from 'react'
import { Loader2, MessageCircleQuestion, Play, Send, Square, X } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { voiceApi, type HostLine } from '@/lib/api/voice'
import { useSpeechPlayer } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { cn } from '@/lib/utils'
import { speechPlayer } from '@/lib/voice/speech-player'
import { MicButton } from './MicButton'

interface EpisodePlayerProps {
  episodeId: string
  src: string
  className?: string
  /** Extra controls shown beside the player (e.g. download). */
  children?: React.ReactNode
}

/**
 * The episode's audio player with "Ask the hosts": playback pauses, the
 * listener asks a question by voice or text, the hosts answer in their own
 * voices from the notebook's sources, then the episode carries on.
 */
export function EpisodePlayer({ episodeId, src, className, children }: EpisodePlayerProps) {
  const { t } = useTranslation()
  const audioRef = useRef<HTMLAudioElement>(null)
  const wasPlaying = useRef(false)
  const [open, setOpen] = useState(false)
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [lines, setLines] = useState<HostLine[]>([])
  const player = useSpeechPlayer()
  const owner = `podcast:${episodeId}`
  const answering = player.owner === owner && player.state !== 'idle'

  const resume = () => {
    if (wasPlaying.current) void audioRef.current?.play().catch(() => undefined)
    wasPlaying.current = false
  }

  const openPanel = () => {
    const audio = audioRef.current
    wasPlaying.current = !!audio && !audio.paused && !audio.ended
    audio?.pause()
    setOpen(true)
  }

  const close = () => {
    if (answering) speechPlayer.stop()
    setOpen(false)
    setLines([])
    setQuestion('')
    resume()
  }

  const ask = async (text: string) => {
    const q = text.trim()
    if (!q || asking) return
    setAsking(true)
    setLines([])
    try {
      const result = await voiceApi.askHosts(episodeId, q)
      setLines(result.lines)
      setQuestion('')
      const finished = await speechPlayer.speak(
        owner,
        result.lines.map((_, index) => String(index)),
        (key, signal) => {
          const line = result.lines[Number(key)]
          return voiceApi.speakAsHost(episodeId, line.speaker, line.text, signal)
        },
      )
      if (finished) {
        setOpen(false)
        setLines([])
        resume()
      }
    } catch (error) {
      toast.error(getApiErrorMessage(error, t, 'voice.podcast.failed'))
    } finally {
      setAsking(false)
    }
  }

  return (
    <div className={cn('space-y-2', className)}>
      <div className="flex flex-col gap-2 rounded-md border bg-card p-2 sm:flex-row sm:items-center">
        <audio ref={audioRef} controls preload="none" src={src} className="w-full min-w-0" />
        <div className="flex flex-shrink-0 gap-2">
          {children}
          {!open && (
            <Button type="button" variant="outline" size="sm" onClick={openPanel}>
              <MessageCircleQuestion className="h-4 w-4" />
              {t('voice.podcast.askHosts')}
            </Button>
          )}
        </div>
      </div>

      {open && (
        <div className="space-y-2 rounded-md border bg-teal-tint p-3">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium">{t('voice.podcast.askTitle')}</p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2"
              onClick={close}
              aria-label={t('voice.podcast.close')}
            >
              <X className="h-4 w-4" />
            </Button>
          </div>

          {lines.length > 0 && (
            <ul className="space-y-1 text-sm">
              {lines.map((line, index) => (
                <li key={index}>
                  <span className="font-medium text-teal">{line.speaker}:</span> {line.text}
                </li>
              ))}
            </ul>
          )}

          {answering ? (
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" variant="outline" onClick={() => speechPlayer.stop()}>
                <Square className="h-3.5 w-3.5 fill-current" />
                {t('voice.reply.stop')}
              </Button>
            </div>
          ) : (
            <>
              <div className="flex items-end gap-2">
                <Textarea
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder={t('voice.podcast.placeholder')}
                  aria-label={t('voice.podcast.placeholder')}
                  rows={2}
                  maxLength={1000}
                  className="min-w-0 flex-1 resize-none bg-card"
                  disabled={asking}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                      e.preventDefault()
                      void ask(question)
                    }
                  }}
                />
                <MicButton onText={(text) => void ask(text)} disabled={asking} />
                <Button
                  type="button"
                  size="icon"
                  className="h-[40px] w-[40px] flex-shrink-0"
                  onClick={() => void ask(question)}
                  disabled={asking || !question.trim()}
                  aria-label={t('voice.podcast.send')}
                >
                  {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                </Button>
              </div>
              {lines.length > 0 && (
                <Button type="button" size="sm" variant="outline" onClick={close}>
                  <Play className="h-3.5 w-3.5" />
                  {t('voice.podcast.resume')}
                </Button>
              )}
              {asking && (
                <p className="text-xs text-muted-foreground" role="status">
                  {t('voice.podcast.thinking')}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
