'use client'

import { useState } from 'react'
import Link from 'next/link'
import { AudioLines } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import {
  useUpdateVoiceSettings,
  useVoices,
  useVoiceSettings,
  useVoiceStatus,
} from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useVoiceStore } from '@/lib/stores/voice-store'
import { SpeakButton } from './SpeakButton'

const DEFAULT_VOICE = '__default__'

/** Voice settings: models in use, reply voice, dictation language, browser preferences. */
export function VoiceSettingsCard() {
  const { t } = useTranslation()
  const { data: status } = useVoiceStatus()
  const { data: settings } = useVoiceSettings()
  const { data: voices } = useVoices(!!status?.tts)
  const update = useUpdateVoiceSettings()
  const [language, setLanguage] = useState<string | null>(null)
  const autoRead = useVoiceStore((s) => s.autoRead)
  const autoSend = useVoiceStore((s) => s.autoSend)
  const setAutoRead = useVoiceStore((s) => s.setAutoRead)
  const setAutoSend = useVoiceStore((s) => s.setAutoSend)

  if (!status || !settings) return null
  const languageValue = language ?? settings.stt_language ?? ''

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <AudioLines className="size-4 text-teal" aria-hidden="true" />
          {t('voice.settings.title')}
        </CardTitle>
        <CardDescription>{t('voice.settings.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-muted-foreground">{t('voice.settings.sttModel')}</dt>
            <dd>{status.stt ? `${status.stt.provider} / ${status.stt.name}` : t('voice.settings.notSet')}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">{t('voice.settings.ttsModel')}</dt>
            <dd>{status.tts ? `${status.tts.provider} / ${status.tts.name}` : t('voice.settings.notSet')}</dd>
          </div>
        </dl>
        {(!status.stt || !status.tts) && (
          <Button asChild variant="outline" size="sm">
            <Link href="/settings/models">{t('voice.settings.chooseModels')}</Link>
          </Button>
        )}

        {status.tts && (
          <div className="flex max-w-md items-end gap-2">
            <div className="min-w-0 flex-1 space-y-1.5">
              <Label htmlFor="voice-reply-voice">{t('voice.settings.replyVoice')}</Label>
              {voices && voices.length > 0 ? (
                <Select
                  value={settings.tts_voice || DEFAULT_VOICE}
                  onValueChange={(value) =>
                    update.mutate({ tts_voice: value === DEFAULT_VOICE ? null : value, stt_language: settings.stt_language })
                  }
                  disabled={update.isPending}
                >
                  <SelectTrigger id="voice-reply-voice" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={DEFAULT_VOICE}>
                      {t('voice.settings.defaultVoice', { voice: settings.effective_voice })}
                    </SelectItem>
                    {voices.map((voice) => (
                      <SelectItem key={voice.id} value={voice.id}>
                        {voice.name}
                        {voice.language ? ` (${voice.language})` : ''}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : (
                <Input
                  id="voice-reply-voice"
                  defaultValue={settings.tts_voice ?? ''}
                  placeholder={settings.effective_voice}
                  maxLength={200}
                  onBlur={(e) => {
                    const value = e.target.value.trim() || null
                    if (value !== (settings.tts_voice ?? null)) {
                      update.mutate({ tts_voice: value, stt_language: settings.stt_language })
                    }
                  }}
                />
              )}
            </div>
            <SpeakButton content={t('voice.settings.sample')} owner="voice-sample" />
          </div>
        )}

        {status.stt && (
          <div className="max-w-md space-y-1.5">
            <Label htmlFor="voice-stt-language">{t('voice.settings.language')}</Label>
            <Input
              id="voice-stt-language"
              value={languageValue}
              maxLength={20}
              placeholder={t('voice.settings.languageAuto')}
              onChange={(e) => setLanguage(e.target.value)}
              onBlur={() => {
                const value = languageValue.trim() || null
                if (value !== (settings.stt_language ?? null)) {
                  update.mutate({ tts_voice: settings.tts_voice, stt_language: value })
                }
              }}
            />
            <p className="text-xs text-muted-foreground">{t('voice.settings.languageHint')}</p>
          </div>
        )}

        <div className="space-y-3 border-t pt-4">
          <p className="text-xs text-muted-foreground">{t('voice.settings.browserOnly')}</p>
          <label className="flex cursor-pointer items-start gap-3">
            <Checkbox className="mt-0.5" checked={autoRead} onCheckedChange={(checked) => setAutoRead(checked === true)} />
            <span>
              <span className="block text-sm font-medium">{t('voice.reply.autoRead')}</span>
              <span className="block text-xs text-muted-foreground">{t('voice.settings.autoReadHint')}</span>
            </span>
          </label>
          <label className="flex cursor-pointer items-start gap-3">
            <Checkbox className="mt-0.5" checked={autoSend} onCheckedChange={(checked) => setAutoSend(checked === true)} />
            <span>
              <span className="block text-sm font-medium">{t('voice.settings.autoSend')}</span>
              <span className="block text-xs text-muted-foreground">{t('voice.settings.autoSendHint')}</span>
            </span>
          </label>
        </div>

        <p className="text-xs text-muted-foreground">
          {t('voice.settings.limits', {
            clip: status.limits.clip_max_seconds,
            minutes: status.limits.recording_max_minutes,
          })}
          {status.local_only ? ` ${t('voice.settings.localOnly')}` : ''}
        </p>
      </CardContent>
    </Card>
  )
}
