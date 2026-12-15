'use client'

import { memo, useCallback, useState, useRef, useEffect, useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { CommentsButton } from '@/components/comments/CommentsButton'
import { Textarea } from '@/components/ui/textarea'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Bot, User, Send, Square, Loader2, FileText, Lightbulb, StickyNote, Clock, RefreshCw, Pencil } from 'lucide-react'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import {
  SourceChatMessage,
  SourceChatContextIndicator,
  BaseChatSession
} from '@/lib/types/api'
import { ModelSelector } from './ModelSelector'
import { ContextIndicator } from '@/components/common/ContextIndicator'
import { SessionManager } from '@/components/sources/SessionManager'
import { MessageActions } from '@/components/sources/MessageActions'
import { convertReferencesToCompactMarkdown, createCompactReferenceLinkComponent } from '@/lib/utils/source-references'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { toast } from 'sonner'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useModelDefaults } from '@/lib/hooks/use-models'
import { VerifiedMarkdown } from '@/components/citations/VerifiedMarkdown'
import type { PassageHighlight, VerificationResult } from '@/lib/types/citations'
import { MicButton } from '@/components/voice/MicButton'
import { AutoReadToggle } from '@/components/voice/AutoReadToggle'
import { VoiceMode, VoiceModeButton } from '@/components/voice/VoiceMode'
import { useAutoRead, type ReplyRef } from '@/components/voice/use-auto-read'
import { useVoiceStore } from '@/lib/stores/voice-store'
import type { ChatTurnMeta, ChatTurnOptions, SendTurnExtras } from '@/lib/types/chat-turn'
import { AnswerDetails, hasAnswerDetails } from '@/components/chat/AnswerDetails'
import { ComposerOptions, useImageAttachments } from '@/components/chat/ComposerOptions'

/**
 * Which per-message controls the composer offers: length and style always;
 * web search, images and documents-only where the chat supports them.
 */
export interface ComposerFeatures {
  web?: boolean
  images?: boolean
  documentsOnly?: boolean
  /** Documents-only before the user changes it (the chat settings). */
  documentsOnlyDefault?: boolean
  /** Switch the column to agent mode (notebook chat). */
  onAgentMode?: () => void
}

/** A chat message, with the turn metadata notebook and Library Chat store. */
export type ChatPanelMessage = SourceChatMessage & { meta?: ChatTurnMeta | null }

interface NotebookContextStats {
  sourcesInsights: number
  sourcesFull: number
  notesCount: number
  tokenCount?: number
  charCount?: number
}

interface ChatPanelProps {
  messages: ChatPanelMessage[]
  isStreaming: boolean
  contextIndicators: SourceChatContextIndicator | null
  // Resolves to false when the send failed
  onSendMessage: (message: string, modelOverride?: string, extras?: SendTurnExtras) => Promise<boolean>
  /** Regenerate the last answer; shows a Regenerate control on it. */
  onRegenerate?: () => Promise<boolean>
  /** Edit and resend the last question; shows an Edit control on it. */
  allowEditLastQuestion?: boolean
  /** Per-message composer options (length, style, web search, images). */
  composerOptions?: ComposerFeatures
  /** Extra controls in the header (export, chat settings). */
  headerActions?: ReactNode
  /** Stops the in-flight answer; renders a Stop control when provided. */
  onStop?: () => void
  modelOverride?: string
  onModelChange?: (model?: string) => void
  // Session management props
  sessions?: BaseChatSession[]
  currentSessionId?: string | null
  onCreateSession?: (title: string) => void
  onSelectSession?: (sessionId: string) => void
  onDeleteSession?: (sessionId: string) => void
  onUpdateSession?: (sessionId: string, title: string) => void
  loadingSessions?: boolean
  // Generic props for reusability
  title?: string
  /** Replaces the default empty-thread line (e.g. for chats that span notebooks). */
  emptyMessage?: string
  contextType?: 'source' | 'notebook'
  // Notebook context stats (for notebook chat)
  notebookContextStats?: NotebookContextStats
  // Notebook ID for saving notes
  notebookId?: string
  /** Citation verification result for an answer, when one exists (ADR-022). */
  verificationFor?: (content: string) => VerificationResult | undefined
}

export function ChatPanel({
  messages,
  isStreaming,
  contextIndicators,
  onSendMessage,
  onRegenerate,
  allowEditLastQuestion = false,
  composerOptions,
  headerActions,
  onStop,
  modelOverride,
  onModelChange,
  sessions = [],
  currentSessionId,
  onCreateSession,
  onSelectSession,
  onDeleteSession,
  onUpdateSession,
  loadingSessions = false,
  title,
  emptyMessage,
  contextType = 'source',
  notebookContextStats,
  notebookId,
  verificationFor
}: ChatPanelProps) {
  const { t } = useTranslation()
  const [sessionManagerOpen, setSessionManagerOpen] = useState(false)
  const scrollAreaRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const { openModal } = useModalManager()

  // Stable reference-click handler so memoized messages don't re-render on
  // composer keystrokes (which no longer re-render this component at all, since
  // the input state lives in the ChatComposer child).
  const handleReferenceClick = useCallback((type: string, id: string, highlight?: PassageHighlight) => {
    const modalType = type === 'source_insight' ? 'insight' : type as 'source' | 'note' | 'insight'

    try {
      if (highlight) {
        // A verified citation: open the source at the supporting passage.
        openModal('source', highlight.sourceId, { start: highlight.start, end: highlight.end })
        return
      }
      openModal(modalType, id)
      // Note: The modal system uses URL parameters and doesn't throw errors for missing items.
      // The modal component itself will handle displaying "not found" states.
      // This try-catch is here for future enhancements or unexpected errors.
    } catch {
      toast.error(t('common.noResults'))
    }
  }, [openModal, t])

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // While the model is still prefilling there is no answer bubble to show yet;
  // once the first token lands the bubble itself is the progress indicator.
  const awaitingFirstToken =
    isStreaming && messages[messages.length - 1]?.type !== 'ai'

  // The newest answer, for reading aloud and for voice mode.
  const lastAi = [...messages].reverse().find((m) => m.type === 'ai')
  const lastReply: ReplyRef | null = lastAi ? { id: lastAi.id, content: lastAi.content } : null
  const lastAiId = lastAi?.id
  const lastHumanId = [...messages].reverse().find(m => m.type === 'human')?.id
  const handleEditResend = useCallback(
    (text: string) => onSendMessage(text, modelOverride, { replaceLastTurn: true }),
    [onSendMessage, modelOverride]
  )

  return (
    <>
    <Card className="@container flex flex-col h-full flex-1 overflow-hidden">
      <CardHeader className="px-4 pb-3 flex-shrink-0 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.13em] text-muted-foreground">
            <span aria-hidden className="h-3.5 w-[3px] rounded-full bg-teal" />
            {title || (contextType === 'source' ? t('chat.chatWith', { name: t('navigation.sources') }) : t('chat.chatWith', { name: t('common.notebook') }))}
          </CardTitle>
          <div className="ml-auto flex items-center gap-1">
          {headerActions}
          {onSelectSession && onCreateSession && onDeleteSession && (
            <Dialog open={sessionManagerOpen} onOpenChange={setSessionManagerOpen}>
              <Button
                variant="ghost"
                size="sm"
                className="gap-2 text-muted-foreground"
                title={t('chat.sessions')}
                onClick={() => setSessionManagerOpen(true)}
                // Switching mid-reply would show the old session's messages (#1391)
                disabled={loadingSessions || isStreaming}
              >
                <Clock className="h-4 w-4" />
                <span className="sr-only text-xs @md:not-sr-only">{t('chat.sessions')}</span>
              </Button>
              <DialogContent className="sm:max-w-[420px] p-0 overflow-hidden">
                <DialogTitle className="sr-only">{t('chat.sessionsTitle')}</DialogTitle>
                <SessionManager
                  sessions={sessions}
                  currentSessionId={currentSessionId ?? null}
                  onCreateSession={(title) => onCreateSession?.(title)}
                  onSelectSession={(sessionId) => {
                    onSelectSession(sessionId)
                    setSessionManagerOpen(false)
                  }}
                  onUpdateSession={(sessionId, title) => onUpdateSession?.(sessionId, title)}
                  onDeleteSession={(sessionId) => onDeleteSession?.(sessionId)}
                  loadingSessions={loadingSessions}
                />
              </DialogContent>
            </Dialog>
          )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="flex-1 flex flex-col min-h-0 p-0">
        <ScrollArea className="flex-1 min-h-0 px-4" ref={scrollAreaRef}>
          <div className="space-y-4 py-4">
            {messages.length === 0 ? (
              <div className="text-center text-muted-foreground py-8">
                <Bot className="h-12 w-12 mx-auto mb-4 opacity-50" />
                <p className="text-sm">
                  {emptyMessage ?? (contextType === 'source' ? t('chat.startConversationSource') : t('chat.startConversationNotebook'))}
                </p>
                <p className="text-xs mt-2">{t('chat.askQuestions')}</p>
              </div>
            ) : (
              messages.map((message) => (
                <ChatMessage
                  key={message.id}
                  message={message}
                  notebookId={notebookId}
                  commentSessionId={currentSessionId}
                  onReferenceClick={handleReferenceClick}
                  verification={message.type === 'ai' ? verificationFor?.(message.content) : undefined}
                  streaming={isStreaming && message.id === lastAiId}
                  onRegenerate={!isStreaming && message.id === lastAiId ? onRegenerate : undefined}
                  onEditResend={
                    allowEditLastQuestion && !isStreaming && message.id === lastHumanId
                      ? handleEditResend
                      : undefined
                  }
                />
              ))
            )}
            {awaitingFirstToken && (
              <div className="flex gap-3 justify-start">
                <div className="flex-shrink-0">
                  <div className="h-8 w-8 rounded-full bg-teal-tint flex items-center justify-center">
                    <Bot className="h-4 w-4 text-teal" />
                  </div>
                </div>
                <div className="rounded-lg px-4 py-2 bg-card border">
                  <Loader2 className="h-4 w-4 animate-spin" />
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
        </ScrollArea>

        {/* Context Indicators */}
        {contextIndicators && (
          <div className="border-t px-4 py-2">
            <div className="flex flex-wrap gap-2 text-xs">
              {contextIndicators.sources?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <FileText className="h-3 w-3" />
                  {t('chat.sourcesCount', { count: contextIndicators.sources.length })}
                </Badge>
              )}
              {contextIndicators.insights?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <Lightbulb className="h-3 w-3" />
                  {contextIndicators.insights.length} {contextIndicators.insights.length === 1 ? t('common.insight') : t('common.insights')}
                </Badge>
              )}
              {contextIndicators.notes?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <StickyNote className="h-3 w-3" />
                  {contextIndicators.notes.length} {contextIndicators.notes.length === 1 ? t('common.note') : t('common.notes')}
                </Badge>
              )}
            </div>
          </div>
        )}

        {/* Notebook Context Indicator */}
        {notebookContextStats && (
          <ContextIndicator
            sourcesInsights={notebookContextStats.sourcesInsights}
            sourcesFull={notebookContextStats.sourcesFull}
            notesCount={notebookContextStats.notesCount}
            tokenCount={notebookContextStats.tokenCount}
            charCount={notebookContextStats.charCount}
          />
        )}

        {/* Input Area */}
        <ChatComposer
          onSendMessage={onSendMessage}
          onStop={onStop}
          isStreaming={isStreaming}
          lastReply={lastReply}
          modelOverride={modelOverride}
          onModelChange={onModelChange}
          composerOptions={composerOptions}
        />
      </CardContent>
    </Card>

    </>
  )
}

// Composer owns the input state so keystrokes (including IME composition) only
// re-render this small component instead of the whole message history.
interface ChatComposerProps {
  onSendMessage: (message: string, modelOverride?: string, extras?: SendTurnExtras) => Promise<boolean>
  composerOptions?: ComposerFeatures
  /** Stops the in-flight answer; renders a Stop control when provided. */
  onStop?: () => void
  isStreaming: boolean
  lastReply?: ReplyRef | null
  modelOverride?: string
  onModelChange?: (model?: string) => void
}

function ChatComposer({
  onSendMessage,
  onStop,
  isStreaming,
  lastReply = null,
  modelOverride,
  onModelChange,
  composerOptions
}: ChatComposerProps) {
  const { t } = useTranslation()
  const chatInputId = useId()
  const [input, setInput] = useState('')
  const [voiceMode, setVoiceMode] = useState(false)
  const autoSend = useVoiceStore((s) => s.autoSend && s.hasHydrated)
  useAutoRead(lastReply, isStreaming, voiceMode)
  const [options, setOptions] = useState<ChatTurnOptions>({})
  const attachImages = useImageAttachments(options, setOptions)

  // Without a default chat model or a per-session override the request can
  // only fail, so don't offer it (Ask does the same). Unknown while loading.
  const { data: modelDefaults } = useModelDefaults()
  const noChatModel = !modelOverride && !!modelDefaults && !modelDefaults.default_chat_model

  const handleSend = async () => {
    const message = input.trim()
    // While a turn streams the Enter press is ignored, not queued: the draft
    // stays in the box and the user presses Enter again once the turn ends.
    if (message && !isStreaming && !noChatModel) {
      setInput('')
      // Give the text back if the send failed, so it isn't lost (#1391),
      // unless something new was typed while it was pending
      const sent = composerOptions
        ? await onSendMessage(message, modelOverride, { options })
        : await onSendMessage(message, modelOverride)
      if (!sent) {
        setInput(currentInput => currentInput || message)
      } else if (options.images?.length) {
        // Images go with one message; length, style and web search stay.
        setOptions(current => ({ ...current, images: [] }))
      }
    }
  }

  // Dictated text goes into the box, or is sent at once when auto-send is on.
  const handleDictation = (text: string) => {
    if (autoSend && !isStreaming && !noChatModel) {
      void onSendMessage(text, modelOverride).then((sent) => {
        if (!sent) setInput((current) => current || text)
      })
      return
    }
    setInput((current) => (current.trim() ? `${current.trimEnd()} ${text}` : text))
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Detect platform for correct modifier key
    const isMac = typeof navigator !== 'undefined' && navigator.userAgent.toUpperCase().indexOf('MAC') >= 0
    const isModifierPressed = isMac ? e.metaKey : e.ctrlKey

    if (e.key === 'Enter' && isModifierPressed) {
      e.preventDefault()
      handleSend()
    }
  }

  // Detect platform for placeholder text
  const isMac = typeof navigator !== 'undefined' && navigator.userAgent.toUpperCase().indexOf('MAC') >= 0
  const keyHint = isMac ? '⌘+Enter' : 'Ctrl+Enter'

  return (
    <div className="flex-shrink-0 p-3 space-y-2 border-t">
      {/* Model, and reading answers aloud (voice mode always does) */}
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        {onModelChange && (
          <div className="flex min-w-0 items-center gap-2">
            <span className="text-xs text-muted-foreground">{t('chat.model')}</span>
            <ModelSelector
              currentModel={modelOverride}
              onModelChange={onModelChange}
              disabled={isStreaming}
            />
          </div>
        )}
        {!voiceMode && <AutoReadToggle />}
      </div>

      {noChatModel && (
        <p className="text-xs text-muted-foreground" role="status">{t('chat.noChatModel')}</p>
      )}

      {voiceMode && (
        <VoiceMode
          onAsk={(question) => onSendMessage(question, modelOverride)}
          lastReply={lastReply}
          isStreaming={isStreaming}
          onEnd={() => setVoiceMode(false)}
        />
      )}

      {composerOptions && (
        <ComposerOptions
          options={options}
          onChange={setOptions}
          allowWeb={composerOptions.web}
          allowImages={composerOptions.images}
          allowDocumentsOnly={composerOptions.documentsOnly}
          documentsOnlyDefault={composerOptions.documentsOnlyDefault}
          onAgentMode={composerOptions.onAgentMode}
        />
      )}

      {/* In a narrow column the buttons go below, so the box keeps its width. */}
      <div className="flex flex-wrap gap-2 items-end min-w-0">
        <Textarea
          id={chatInputId}
          name="chat-message"
          autoComplete="off"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          onPaste={(e) => {
            if (!composerOptions?.images) return
            const files = Array.from(e.clipboardData?.files ?? []).filter(f => f.type.startsWith('image/'))
            if (files.length) {
              e.preventDefault()
              void attachImages(files)
            }
          }}
          placeholder={`${t('chat.sendPlaceholder')} (${t('chat.pressToSend', { key: keyHint })})`}
          // Left editable while streaming so the next question can be typed
          // ahead; `handleSend` ignores the send until the turn ends.
          className="flex-[1_1_16rem] min-h-[40px] max-h-[100px] resize-none py-2 px-3 min-w-0"
          rows={1}
        />
        <div className="ml-auto flex gap-2">
        {!voiceMode && (
          <>
            <MicButton onText={handleDictation} disabled={noChatModel} />
            <VoiceModeButton onClick={() => setVoiceMode(true)} disabled={noChatModel} />
          </>
        )}
        {isStreaming && onStop ? (
          <Button
            onClick={onStop}
            size="icon"
            variant="outline"
            className="h-[40px] w-[40px] flex-shrink-0"
            aria-label={t('chat.stop')}
            title={t('chat.stop')}
          >
            <Square className="h-4 w-4 fill-current" />
          </Button>
        ) : (
          <Button
            onClick={handleSend}
            disabled={!input.trim() || isStreaming || noChatModel}
            size="icon"
            className="h-[40px] w-[40px] flex-shrink-0"
            aria-label={t('chat.send')}
          >
            {isStreaming ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Send className="h-4 w-4" />
            )}
          </Button>
        )}
        </div>
      </div>
    </div>
  )
}

// Single chat message row. Memoized so historical messages don't re-render when
// unrelated state (e.g. the composer input) changes.
interface ChatMessageProps {
  message: ChatPanelMessage
  notebookId?: string
  onReferenceClick: (type: string, id: string, highlight?: PassageHighlight) => void
  verification?: VerificationResult
  /** This answer is still being written. */
  streaming?: boolean
  onRegenerate?: () => Promise<boolean>
  onEditResend?: (text: string) => Promise<boolean>
  /** The saved chat this answer is in: people comment on its answers. */
  commentSessionId?: string | null
}

/** A chat answer as comments name it: `chat_session:<id>#<message id>`. */
function chatAnswerTarget(sessionId: string, messageId: string): string {
  const session = sessionId.includes(':') ? sessionId : `chat_session:${sessionId}`
  return `${session}#${messageId}`
}

const ChatMessage = memo(function ChatMessage({
  message,
  notebookId,
  commentSessionId,
  onReferenceClick,
  verification,
  streaming = false,
  onRegenerate,
  onEditResend
}: ChatMessageProps) {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(message.content)
  const images = Array.isArray(message.meta?.images) ? message.meta.images : []
  return (
    <div
      className={`flex gap-3 ${
        message.type === 'human' ? 'justify-end' : 'justify-start'
      }`}
    >
      {message.type === 'ai' && (
        <div className="flex-shrink-0">
          <div className="h-8 w-8 rounded-full bg-teal-tint flex items-center justify-center">
            <Bot className="h-4 w-4 text-teal" />
          </div>
        </div>
      )}
      <div className="flex flex-col gap-2 max-w-[80%] min-w-0">
        <div
          className={`rounded-lg px-4 py-2 border ${
            message.type === 'human'
              ? 'bg-muted'
              : 'bg-card'
          }`}
        >
          {message.type === 'ai' ? (
            message.content ? (
              <AIMessageContent
                content={message.content}
                onReferenceClick={onReferenceClick}
                verification={verification}
              />
            ) : (
              streaming && <Loader2 className="h-4 w-4 animate-spin" aria-label={t('chatFeatures.message.writing')} />
            )
          ) : editing ? (
            <div className="space-y-2">
              <Textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-label={t('chatFeatures.message.editQuestion')}
                className="min-h-[60px] text-sm"
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setDraft(message.content) }}>
                  {t('common.cancel')}
                </Button>
                <Button
                  size="sm"
                  disabled={!draft.trim()}
                  onClick={async () => {
                    setEditing(false)
                    const sent = await onEditResend?.(draft.trim())
                    if (!sent) setDraft(message.content)
                  }}
                >
                  {t('chatFeatures.message.resend')}
                </Button>
              </div>
            </div>
          ) : (
            <>
              {images.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-2">
                  {images.map((image, index) => (
                    // eslint-disable-next-line @next/next/no-img-element -- data URL from the message
                    <img
                      key={index}
                      src={image.data_url}
                      alt={t('chatFeatures.composer.imageAlt', { n: index + 1 })}
                      className="h-20 w-20 rounded-md border object-cover"
                    />
                  ))}
                </div>
              )}
              <p className="text-sm [overflow-wrap:anywhere]">{message.content}</p>
            </>
          )}
        </div>
        {message.type === 'ai' && hasAnswerDetails(message.meta) && (
          <AnswerDetails meta={message.meta} onReferenceClick={onReferenceClick} streaming={streaming} />
        )}
        {message.type === 'ai' && (
          <div className="flex items-center gap-1">
            <MessageActions
              content={message.content}
              notebookId={notebookId}
              speakOwner={`reply:${message.id}`}
            />
            {notebookId && commentSessionId && !streaming && !/^(ai|temp)-/.test(message.id) && (
              <CommentsButton
                compact
                notebookId={notebookId}
                target={{ kind: 'chat_message', id: chatAnswerTarget(commentSessionId, message.id) }}
              />
            )}
            {onRegenerate && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 gap-1 px-2 text-xs text-muted-foreground"
                onClick={() => { void onRegenerate() }}
                title={t('chatFeatures.message.regenerateHint')}
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                {t('chatFeatures.message.regenerate')}
              </Button>
            )}
          </div>
        )}
        {message.type === 'human' && onEditResend && !editing && (
          <div className="flex justify-end">
            <Button
              variant="ghost"
              size="sm"
              className="h-7 gap-1 px-2 text-xs text-muted-foreground"
              onClick={() => { setDraft(message.content); setEditing(true) }}
            >
              <Pencil className="h-3.5 w-3.5" aria-hidden />
              {t('chatFeatures.message.edit')}
            </Button>
          </div>
        )}
      </div>
      {message.type === 'human' && (
        <div className="flex-shrink-0">
          <div className="h-8 w-8 rounded-full bg-muted border flex items-center justify-center">
            <User className="h-4 w-4 text-muted-foreground" />
          </div>
        </div>
      )}
    </div>
  )
})

// Helper component to render AI messages with clickable references
function AIMessageContent({
  content,
  onReferenceClick,
  verification
}: {
  content: string
  onReferenceClick: (type: string, id: string, highlight?: PassageHighlight) => void
  verification?: VerificationResult
}) {
  const { t } = useTranslation()
  // Convert references to compact markdown with numbered citations
  const markdownWithCompactRefs = convertReferencesToCompactMarkdown(content, t('common.references'))

  // Create custom link component for compact references
  const LinkComponent = createCompactReferenceLinkComponent(onReferenceClick)

  if (verification) {
    return (
      <VerifiedMarkdown
        markdown={markdownWithCompactRefs}
        result={verification}
        onReferenceClick={onReferenceClick}
      />
    )
  }

  return (
    <MarkdownRenderer components={{
      a: LinkComponent
    }}>
      {markdownWithCompactRefs}
    </MarkdownRenderer>
  )
}
