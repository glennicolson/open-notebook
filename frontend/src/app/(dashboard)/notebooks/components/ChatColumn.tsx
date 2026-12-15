'use client'

import { useMemo, useState } from 'react'
import { useNotebookChat } from '@/lib/hooks/use-notebook-chat'
import { useNotes } from '@/lib/hooks/use-notes'
import { ChatPanel } from '@/components/sources/ChatPanel'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Card, CardContent } from '@/components/ui/card'
import { AlertCircle } from 'lucide-react'
import { ContextSelections } from '../[id]/page'
import { useTranslation } from '@/lib/hooks/use-translation'
import { SourceListResponse } from '@/lib/types/api'
import { useAnswerVerifications } from '@/lib/hooks/use-citation-verification'
import { ExportChatMenu } from '@/components/chat/ExportChatMenu'
import { NotebookChatSettingsButton } from '@/components/chat/NotebookChatSettingsButton'
import { NotebookAgentPanel } from '@/components/agents/NotebookAgentPanel'

interface ChatColumnProps {
  notebookId: string
  contextSelections: ContextSelections
  sources: SourceListResponse[]
  sourcesLoading: boolean
}

export function ChatColumn({ notebookId, contextSelections, sources, sourcesLoading }: ChatColumnProps) {
  const { t } = useTranslation()

  // Fetch notes for this notebook
  const { data: notes = [], isLoading: notesLoading } = useNotes(notebookId)

  // Initialize notebook chat hook
  const chat = useNotebookChat({
    notebookId,
    sources,
    notes,
    contextSelections
  })

  // Calculate context stats for indicator
  const contextStats = useMemo(() => {
    let sourcesInsights = 0
    let sourcesFull = 0
    let notesCount = 0

    // Count sources by mode
    sources.forEach(source => {
      const mode = contextSelections.sources[source.id]
      if (mode === 'insights') {
        sourcesInsights++
      } else if (mode === 'full') {
        sourcesFull++
      }
    })

    // Count notes that are included (not 'off')
    notes.forEach(note => {
      const mode = contextSelections.notes[note.id]
      if (mode === 'full') {
        notesCount++
      }
    })

    return {
      sourcesInsights,
      sourcesFull,
      notesCount,
      tokenCount: chat.tokenCount,
      charCount: chat.charCount
    }
  }, [sources, notes, contextSelections, chat.tokenCount, chat.charCount])

  // Citations are checked against what the answer could see: the same
  // context selection the chat sends with each message.
  const verificationScope = useMemo(() => {
    const context_config: { sources: Record<string, string>; notes: Record<string, string> } = { sources: {}, notes: {} }
    sources.forEach(source => {
      const mode = contextSelections.sources[source.id]
      context_config.sources[source.id] = mode === 'insights' ? 'insights' : mode === 'full' ? 'full content' : 'not in'
    })
    notes.forEach(note => {
      context_config.notes[note.id] = contextSelections.notes[note.id] === 'full' ? 'full content' : 'not in'
    })
    return { sessionId: chat.currentSessionId, notebookId, contextConfig: context_config }
  }, [sources, notes, contextSelections, chat.currentSessionId, notebookId])
  const verificationFor = useAnswerVerifications(verificationScope, chat.messages, chat.isSending)
  // Agent mode: the general agent with this notebook, in place of the chat.
  const [agentMode, setAgentMode] = useState(false)

  // Show loading state while sources/notes are being fetched
  if (sourcesLoading || notesLoading) {
    return (
      <Card className="h-full flex flex-col">
        <CardContent className="flex-1 flex items-center justify-center">
          <LoadingSpinner size="lg" />
        </CardContent>
      </Card>
    )
  }

  // Show error state if data fetch failed (unlikely but good to handle)
  if (!sources && !notes) {
    return (
      <Card className="h-full flex flex-col">
        <CardContent className="flex-1 flex items-center justify-center">
          <div className="text-center text-muted-foreground">
            <AlertCircle className="h-12 w-12 mx-auto mb-4 opacity-50" />
            <p className="text-sm">{t('chat.unableToLoadChat')}</p>
            <p className="text-xs mt-2">{t('common.refreshPage') || 'Please try refreshing the page'}</p>
          </div>
        </CardContent>
      </Card>
    )
  }

  if (agentMode) {
    return (
      <Card className="h-full flex flex-col">
        <CardContent className="flex min-h-0 flex-1 flex-col p-4">
          <NotebookAgentPanel notebookId={notebookId} onExit={() => setAgentMode(false)} />
        </CardContent>
      </Card>
    )
  }

  return (
    <ChatPanel
      title={t('chat.chatWithNotebook')}
      contextType="notebook"
      messages={chat.messages}
      isStreaming={chat.isSending}
      onStop={chat.stopStreaming}
      contextIndicators={null}
      onSendMessage={(message, modelOverride, extras) => chat.sendMessage(message, modelOverride, extras)}
      onRegenerate={() => chat.regenerate()}
      allowEditLastQuestion
      composerOptions={{ web: true, images: true, onAgentMode: () => setAgentMode(true) }}
      headerActions={
        <>
          <NotebookChatSettingsButton notebookId={notebookId} />
          {chat.currentSessionId && (
            <ExportChatMenu sessionId={chat.currentSessionId} disabled={chat.isSending} />
          )}
        </>
      }
      modelOverride={chat.currentSession?.model_override ?? chat.pendingModelOverride ?? undefined}
      onModelChange={(model) => chat.setModelOverride(model ?? null)}
      sessions={chat.sessions}
      currentSessionId={chat.currentSessionId}
      onCreateSession={(title) => chat.createSession(title)}
      onSelectSession={chat.switchSession}
      onUpdateSession={(sessionId, title) => chat.updateSession(sessionId, { title })}
      onDeleteSession={chat.deleteSession}
      loadingSessions={chat.loadingSessions}
      notebookContextStats={contextStats}
      notebookId={notebookId}
      verificationFor={verificationFor}
    />
  )
}
