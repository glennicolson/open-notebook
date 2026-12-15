'use client'

import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Check, ChevronRight, Loader2, Send, Square, Wrench, X } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { Textarea } from '@/components/ui/textarea'
import type { ChatItem, PendingApproval } from '@/lib/agents/stream'
import { useAgentChat } from '@/lib/hooks/use-agent-chat'
import { useTranslation } from '@/lib/hooks/use-translation'
import { AgentAttachmentView } from './AgentAttachment'
import { ArgsPreview, RiskBadge } from './shared'

function ToolItem({ item }: { item: Extract<ChatItem, { kind: 'tool' }> }) {
  const { t } = useTranslation()
  const status =
    item.status === 'running'
      ? t('agents.toolRunning')
      : item.status === 'ok'
        ? t('agents.toolDone')
        : item.status === 'denied'
          ? t('agents.toolDenied')
          : t('agents.toolFailed')
  return (
    <Collapsible className="rounded-md border text-sm">
      <CollapsibleTrigger className="group flex w-full items-center gap-2 px-3 py-2 text-left">
        <ChevronRight className="h-4 w-4 transition-transform group-data-[state=open]:rotate-90" />
        <Wrench className="h-4 w-4 text-muted-foreground" />
        <span className="flex-1 truncate font-medium">{item.label}</span>
        {item.status === 'running' ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
        <Badge variant={item.status === 'ok' ? 'secondary' : item.status === 'running' ? 'outline' : 'destructive'}>
          {status}
        </Badge>
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-2 border-t px-3 py-2">
        <ArgsPreview args={item.args} />
        {item.output ? (
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md bg-muted p-2 text-xs">
            {item.output}
          </pre>
        ) : null}
        {item.error ? <p className="text-xs text-destructive">{item.error}</p> : null}
      </CollapsibleContent>
    </Collapsible>
  )
}

function ApprovalCard({
  approval,
  decision,
  onDecide,
  disabled,
}: {
  approval: PendingApproval
  decision: boolean | undefined
  onDecide: (approved: boolean) => void
  disabled: boolean
}) {
  const { t } = useTranslation()
  return (
    <Card className="border-warn bg-warn-tint">
      <CardContent className="space-y-2 p-3">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-warn" />
          <span className="flex-1 font-medium">{t('agents.approvalTitle', { tool: approval.label })}</span>
          <RiskBadge risk={approval.risk} />
        </div>
        {approval.summary ? <p className="text-sm">{approval.summary}</p> : null}
        <ArgsPreview args={approval.args} />
        <div className="flex gap-2">
          <Button
            size="sm"
            variant={decision === true ? 'default' : 'outline'}
            onClick={() => onDecide(true)}
            disabled={disabled}
          >
            <Check className="mr-1 h-4 w-4" />
            {t('agents.approve')}
          </Button>
          <Button
            size="sm"
            variant={decision === false ? 'destructive' : 'outline'}
            onClick={() => onDecide(false)}
            disabled={disabled}
          >
            <X className="mr-1 h-4 w-4" />
            {t('agents.decline')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

export function AgentChat({ runId }: { runId: string }) {
  const { t } = useTranslation()
  const { state, isLoading, streaming, send, stop } = useAgentChat(runId)
  const [text, setText] = useState('')
  const [decisions, setDecisions] = useState<Record<string, boolean>>({})
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [state.items.length, state.pending.length])

  const pending = state.pending
  const allDecided = pending.length > 0 && pending.every((item) => item.toolCallId in decisions)

  const submitMessage = () => {
    const message = text.trim()
    if (!message) return
    setText('')
    void send({ message })
  }

  const submitDecisions = () => {
    const chosen = Object.fromEntries(
      pending.map((item) => [item.toolCallId, decisions[item.toolCallId] === true])
    )
    setDecisions({})
    void send({ decisions: chosen })
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {isLoading ? <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /> : null}
        {!isLoading && state.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('agents.chatEmpty')}</p>
        ) : null}
        {state.items.map((item, index) => {
          if (item.kind === 'user') {
            return (
              <div key={index} className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-lg bg-muted px-3 py-2 text-sm">
                {item.text}
              </div>
            )
          }
          if (item.kind === 'assistant') {
            return (
              <div key={index} className="max-w-[95%] text-sm">
                <MarkdownRenderer>{item.text}</MarkdownRenderer>
              </div>
            )
          }
          if (item.kind === 'tool') return <ToolItem key={index} item={item} />
          if (item.kind === 'attachment') return <AgentAttachmentView key={index} attachment={item.attachment} />
          return (
            <p key={index} className="rounded-md bg-destructive-tint px-3 py-2 text-sm text-destructive">
              {item.text || t('agents.runFailed')}
            </p>
          )
        })}
        {pending.length > 0 ? (
          <div className="space-y-2">
            <p className="text-sm font-medium">{t('agents.approvalsWaiting')}</p>
            {pending.map((approval) => (
              <ApprovalCard
                key={approval.toolCallId}
                approval={approval}
                decision={decisions[approval.toolCallId]}
                disabled={streaming}
                onDecide={(approved) =>
                  setDecisions((current) => ({ ...current, [approval.toolCallId]: approved }))
                }
              />
            ))}
            <Button onClick={submitDecisions} disabled={!allDecided || streaming}>
              {t('agents.continueRun')}
            </Button>
          </div>
        ) : null}
        {streaming ? (
          <div className="flex items-center gap-2 text-sm text-teal">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('agents.working')}
          </div>
        ) : null}
        <div ref={bottomRef} />
      </div>

      <div className="mt-3 flex items-end gap-2 border-t pt-3">
        <Textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={pending.length ? t('agents.decideFirst') : t('agents.messagePlaceholder')}
          aria-label={t('agents.messagePlaceholder')}
          disabled={pending.length > 0}
          rows={2}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              if (!streaming) submitMessage()
            }
          }}
        />
        {streaming ? (
          <Button variant="outline" onClick={stop} aria-label={t('agents.stop')}>
            <Square className="h-4 w-4" />
          </Button>
        ) : (
          <Button onClick={submitMessage} disabled={!text.trim() || pending.length > 0} aria-label={t('agents.send')}>
            <Send className="h-4 w-4" />
          </Button>
        )}
      </div>
    </div>
  )
}
