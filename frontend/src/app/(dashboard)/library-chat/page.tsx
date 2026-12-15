'use client'

import { useCallback, useMemo, useState } from 'react'
import { AppShell } from '@/components/layout/AppShell'
import { ChatPanel } from '@/components/sources/ChatPanel'
import { LibraryChatSessionList } from '@/components/library-chat/LibraryChatSessionList'
import { NewLibraryChatDialog } from '@/components/library-chat/NewLibraryChatDialog'
import { describeScope } from '@/components/library-chat/scope'
import { useAnswerVerifications } from '@/lib/hooks/use-citation-verification'
import { useLibraryChat } from '@/lib/hooks/use-library-chat'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useCollections } from '@/lib/hooks/use-collections'
import { useTranslation } from '@/lib/hooks/use-translation'
import { LibraryScope } from '@/lib/types/library-chat'
import { ExportChatMenu } from '@/components/chat/ExportChatMenu'

export default function LibraryChatPage() {
  const { t } = useTranslation()
  const [newChatOpen, setNewChatOpen] = useState(false)
  const chat = useLibraryChat()
  // Only for naming scopes; the chat itself never sends notebook content.
  const { data: notebooks } = useNotebooks(false)
  const { data: collections } = useCollections()

  const scopeLabel = useCallback(
    (scope: LibraryScope | undefined) => describeScope(scope, t, { notebooks, collections }),
    [t, notebooks, collections]
  )

  // Citations are checked against the passages retrieved for each question.
  // The server rebuilds them from the session, so the session is the scope.
  const verificationScope = useMemo(
    () => (chat.currentSessionId ? { sessionId: chat.currentSessionId } : undefined),
    [chat.currentSessionId]
  )
  const verificationFor = useAnswerVerifications(verificationScope, chat.messages, chat.isSending)

  const currentScope = chat.currentSession?.scope
  // "Save to note" needs one notebook to save into; it has one only when the
  // scope resolves to exactly one.
  const singleNotebookId =
    chat.resolvedNotebookIds?.length === 1 ? chat.resolvedNotebookIds[0] : undefined

  return (
    <AppShell>
      <div className="flex min-h-0 flex-1 flex-col gap-4 p-6">
        <div className="flex-shrink-0">
          <h1 className="font-display text-2xl font-bold tracking-tight">{t('libraryChat.title')}</h1>
          <p className="mt-1 text-muted-foreground">{t('libraryChat.description')}</p>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-4 lg:flex-row">
          <div className="max-h-64 lg:max-h-none lg:w-80 lg:flex-shrink-0">
            <LibraryChatSessionList
              sessions={chat.sessions}
              currentSessionId={chat.currentSessionId}
              loading={chat.loadingSessions}
              disabled={chat.isSending}
              scopeLabel={scopeLabel}
              onNew={() => setNewChatOpen(true)}
              onSelect={chat.switchSession}
              onRename={(sessionId, title) => chat.updateSession(sessionId, { title })}
              onDelete={chat.deleteSession}
            />
          </div>

          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            <ChatPanel
              title={`${t('libraryChat.title')} · ${scopeLabel(currentScope)}`}
              emptyMessage={t('libraryChat.emptyState')}
              contextType="notebook"
              messages={chat.messages}
              isStreaming={chat.isSending}
              onStop={chat.stopStreaming}
              contextIndicators={null}
              onSendMessage={(message, modelOverride, extras) => chat.sendMessage(message, modelOverride, extras)}
              onRegenerate={() => chat.regenerate()}
              allowEditLastQuestion
              composerOptions={{ web: true, images: true }}
              headerActions={
                chat.currentSessionId ? (
                  <ExportChatMenu sessionId={chat.currentSessionId} disabled={chat.isSending} />
                ) : undefined
              }
              modelOverride={chat.currentSession?.model_override ?? chat.pendingModelOverride ?? undefined}
              onModelChange={(model) => chat.setModelOverride(model ?? null)}
              notebookId={singleNotebookId}
              verificationFor={verificationFor}
            />
          </div>
        </div>
      </div>

      <NewLibraryChatDialog
        open={newChatOpen}
        onOpenChange={setNewChatOpen}
        onCreate={chat.createSession}
        isCreating={chat.isCreatingSession}
      />
    </AppShell>
  )
}
