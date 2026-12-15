'use client'

import { useState } from 'react'
import { Bot, Plus, Trash2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import type { AgentRun } from '@/lib/api/agents'
import {
  useAgentRuns,
  useCreateAgentRun,
  useCustomAgents,
  useDeleteAgentRun,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'
import { AgentChat } from './AgentChat'
import { formatWhen, OptionalModelSelect, OptionalNotebookSelect } from './shared'

const GENERAL = '__general__'

export function AgentConversations() {
  const { t } = useTranslation()
  const [notebookId, setNotebookId] = useState<string | null>(null)
  const [agentId, setAgentId] = useState<string>(GENERAL)
  const [modelId, setModelId] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<AgentRun | null>(null)
  const { data: runs = [], isLoading } = useAgentRuns(notebookId)
  const { data: agents = [] } = useCustomAgents()
  const create = useCreateAgentRun()
  const remove = useDeleteAgentRun()

  const startNew = () =>
    create.mutate(
      {
        notebook_id: notebookId,
        agent_id: agentId === GENERAL ? null : agentId,
        model_id: modelId,
        title: '',
      },
      { onSuccess: (run) => setSelected(run.id) }
    )

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 lg:flex-row">
      <div className="flex flex-col gap-3 lg:w-80 lg:flex-shrink-0">
        <Card>
          <CardContent className="space-y-3 p-4">
            <OptionalNotebookSelect
              label={t('agents.notebook')}
              noneLabel={t('agents.noNotebook')}
              value={notebookId}
              onChange={(value) => {
                setNotebookId(value)
                setSelected(null)
              }}
            />
            <div className="space-y-1">
              <Label htmlFor="agent-choice">{t('agents.agent')}</Label>
              <Select value={agentId} onValueChange={setAgentId}>
                <SelectTrigger id="agent-choice">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={GENERAL}>{t('agents.generalAgent')}</SelectItem>
                  {agents.map((agent) => (
                    <SelectItem key={agent.id} value={agent.id}>
                      {agent.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <OptionalModelSelect
              label={t('agents.model')}
              noneLabel={t('agents.defaultModel')}
              value={modelId}
              onChange={setModelId}
            />
            <Button className="w-full" onClick={startNew} disabled={create.isPending}>
              <Plus className="mr-2 h-4 w-4" />
              {t('agents.newConversation')}
            </Button>
          </CardContent>
        </Card>
        <div className="max-h-72 space-y-1 overflow-y-auto lg:max-h-none lg:flex-1">
          {!isLoading && runs.length === 0 ? (
            <p className="px-1 text-sm text-muted-foreground">{t('agents.noConversations')}</p>
          ) : null}
          {runs.map((run) => (
            <div
              key={run.id}
              className={cn(
                'group flex items-center gap-2 rounded-md px-2 py-2 text-sm hover:bg-accent',
                selected === run.id && 'bg-accent'
              )}
            >
              <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setSelected(run.id)}>
                <div className="truncate font-medium">{run.title || t('agents.untitled')}</div>
                <div className="truncate text-xs text-muted-foreground">{formatWhen(run.updated || run.created)}</div>
              </button>
              {run.status === 'awaiting_approval' ? <Badge variant="outline">{t('agents.needsYou')}</Badge> : null}
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 opacity-60 group-hover:opacity-100"
                aria-label={t('common.delete')}
                onClick={() => setDeleting(run)}
              >
                <Trash2 className="h-4 w-4 text-destructive" />
              </Button>
            </div>
          ))}
        </div>
      </div>
      <Card className="flex min-h-[60vh] min-w-0 flex-1 flex-col">
        <CardContent className="flex min-h-0 flex-1 flex-col p-4">
          {selected ? (
            <AgentChat key={selected} runId={selected} />
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center text-muted-foreground">
              <Bot className="h-8 w-8 text-teal" />
              <p className="max-w-sm text-sm">{t('agents.pickConversation')}</p>
            </div>
          )}
        </CardContent>
      </Card>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteConversationTitle')}
        description={t('agents.deleteConversationDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() =>
          deleting &&
          remove.mutate(deleting.id, {
            onSettled: () => {
              if (selected === deleting.id) setSelected(null)
              setDeleting(null)
            },
          })
        }
      />
    </div>
  )
}
