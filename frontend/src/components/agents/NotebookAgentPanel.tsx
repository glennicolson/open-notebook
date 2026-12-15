'use client'

import { useState } from 'react'
import { ArrowLeft, Bot, Plus } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useAgentRuns, useCreateAgentRun } from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'
import { AgentChat } from './AgentChat'

interface NotebookAgentPanelProps {
  notebookId: string
  /** Back to the notebook's regular chat. */
  onExit: () => void
}

/**
 * Agent mode of a notebook's chat column (ADR-038): the general agent with
 * this notebook, in place of the regular chat. It has its own tools (web
 * search, notes, data analysis with charts), so the regular composer's
 * options (length, style, web, images) do not apply here.
 */
export function NotebookAgentPanel({ notebookId, onExit }: NotebookAgentPanelProps) {
  const { t } = useTranslation()
  const { data: runs = [], isLoading } = useAgentRuns(notebookId)
  const create = useCreateAgentRun()
  const [chosen, setChosen] = useState<string | null>(null)
  // The latest conversation of this notebook, until the user picks another.
  const selected = chosen ?? runs[0]?.id ?? null

  const startNew = () =>
    create.mutate(
      { notebook_id: notebookId, agent_id: null, model_id: null, title: '' },
      { onSuccess: (run) => setChosen(run.id) }
    )

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="sm" className="gap-1 px-2" onClick={onExit}>
          <ArrowLeft className="h-4 w-4" aria-hidden />
          {t('chatFeatures.composer.backToChat')}
        </Button>
        <span className="flex items-center gap-1.5 text-sm font-medium">
          <Bot className="h-4 w-4 text-teal" aria-hidden />
          {t('chatFeatures.composer.agentMode')}
        </span>
        <div className="ml-auto flex items-center gap-2">
          {runs.length > 0 && (
            <Select value={selected ?? undefined} onValueChange={setChosen}>
              <SelectTrigger className="h-8 w-44 text-xs" aria-label={t('agents.tabChat')}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {runs.map((run) => (
                  <SelectItem key={run.id} value={run.id}>
                    {run.title || t('agents.untitled')}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          <Button size="sm" variant="outline" onClick={startNew} disabled={create.isPending}>
            <Plus className="mr-1 h-4 w-4" aria-hidden />
            {t('agents.newConversation')}
          </Button>
        </div>
      </div>
      {selected ? (
        <AgentChat key={selected} runId={selected} />
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center text-muted-foreground">
          <Bot className="h-8 w-8 text-teal" aria-hidden />
          {!isLoading && <p className="max-w-sm text-sm">{t('chatFeatures.composer.agentModeHint')}</p>}
        </div>
      )}
    </div>
  )
}
