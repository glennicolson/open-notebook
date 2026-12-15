'use client'

import { MessageSquareText } from 'lucide-react'

import { AppShell } from '@/components/layout/AppShell'
import { useTranslation } from '@/lib/hooks/use-translation'

import { ChatDefaultsCard } from './components/ChatDefaultsCard'
import { ChatPresetsCard } from './components/ChatPresetsCard'
import { ChatRoutingCard } from './components/ChatRoutingCard'
import { VisionOverridesCard } from './components/VisionOverridesCard'

/** Settings → Chat: answer defaults, instruction presets, model routing and image support. */
export default function ChatSettingsPage() {
  const { t } = useTranslation()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <div>
              <h1 className="flex items-center gap-2 font-display text-2xl font-bold tracking-tight">
                <MessageSquareText className="size-6 text-teal" aria-hidden="true" />
                {t('chatFeatures.notebookSettings.pageTitle')}
              </h1>
              <p className="mt-1 text-sm text-muted-foreground">
                {t('chatFeatures.notebookSettings.pageDescription')}
              </p>
            </div>
            <ChatDefaultsCard />
            <ChatPresetsCard />
            <ChatRoutingCard />
            <VisionOverridesCard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
