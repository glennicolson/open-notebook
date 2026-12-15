'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { VoiceSettingsCard } from '@/components/voice/VoiceSettingsCard'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Voice: dictation, reading aloud and recordings. */
export default function VoicePage() {
  const { t } = useTranslation()

  return (
    <SettingsPage title={t('voice.settings.title')}>
      <VoiceSettingsCard />
    </SettingsPage>
  )
}
