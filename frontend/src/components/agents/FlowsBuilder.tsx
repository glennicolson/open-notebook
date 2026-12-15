'use client'

import { useState } from 'react'
import { ArrowDown, ArrowUp, Loader2, Pencil, Play, Plus, Trash2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import {
  argsTemplate,
  fromApiSteps,
  moveStep,
  newStep,
  toApiSteps,
  type ApiFlowStep,
  type FlowStepDraft,
  type FlowStepType,
} from '@/lib/agents/flow-steps'
import type { AgentAttachment } from '@/lib/agents/stream'
import type { AgentFlow, FlowRunResult } from '@/lib/api/agents'
import {
  useAgentFlows,
  useAgentTools,
  useDeleteAgentFlow,
  useRunAgentFlow,
  useSaveAgentFlow,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'
import { AgentAttachmentView } from './AgentAttachment'
import { ArgsPreview, OptionalModelSelect, OptionalNotebookSelect, RiskBadge } from './shared'

// The server fills these in; passed as values so i18next prints them as-is.
const PLACEHOLDERS = { input: '{{input}}', last: '{{last}}', stepOne: '{{step1}}' }

interface FlowDraft {
  id?: string
  name: string
  description: string
  model_id: string | null
  steps: FlowStepDraft[]
}

function FlowEditor({ initial, onDone }: { initial: FlowDraft; onDone: () => void }) {
  const { t } = useTranslation()
  const { data: tools = [] } = useAgentTools()
  const save = useSaveAgentFlow()
  const [draft, setDraft] = useState<FlowDraft>(initial)
  const [problem, setProblem] = useState<string | null>(null)

  const setStep = (index: number, patch: Partial<FlowStepDraft>) =>
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step, i) => (i === index ? { ...step, ...patch } : step)),
    }))

  const submit = () => {
    const result = toApiSteps(draft.steps)
    if ('problem' in result) {
      const { index, field } = result.problem
      setProblem(
        t(field === 'prompt' ? 'agents.stepNeedsPrompt' : field === 'tool' ? 'agents.stepNeedsTool' : 'agents.stepBadArgs', {
          step: index + 1,
        })
      )
      return
    }
    setProblem(null)
    save.mutate(
      {
        id: draft.id,
        payload: {
          name: draft.name.trim(),
          description: draft.description,
          model_id: draft.model_id,
          steps: result.steps,
        },
      },
      { onSuccess: onDone }
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{draft.id ? t('agents.editFlow') : t('agents.newFlow')}</CardTitle>
        <CardDescription>{t('agents.flowHint')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="flow-name">{t('common.name')}</Label>
            <Input id="flow-name" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          </div>
          <OptionalModelSelect
            label={t('agents.model')}
            noneLabel={t('agents.defaultModel')}
            value={draft.model_id}
            onChange={(model_id) => setDraft({ ...draft, model_id })}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="flow-description">{t('common.description')}</Label>
          <Input
            id="flow-description"
            value={draft.description}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })}
          />
        </div>

        <ol className="space-y-3">
          {draft.steps.map((step, index) => (
            <li key={step.key} className="space-y-2 rounded-md border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{t('agents.stepN', { step: index + 1 })}</span>
                <Select
                  value={step.type}
                  onValueChange={(type) => setStep(index, { type: type as FlowStepType })}
                >
                  <SelectTrigger className="h-8 w-36" aria-label={t('agents.stepType')}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="prompt">{t('agents.stepPrompt')}</SelectItem>
                    <SelectItem value="tool">{t('agents.stepTool')}</SelectItem>
                  </SelectContent>
                </Select>
                <Input
                  className="h-8 flex-1"
                  placeholder={t('agents.stepLabel')}
                  aria-label={t('agents.stepLabel')}
                  value={step.label}
                  onChange={(event) => setStep(index, { label: event.target.value })}
                />
                <Button variant="ghost" size="icon" aria-label={t('agents.moveUp')} disabled={index === 0}
                  onClick={() => setDraft({ ...draft, steps: moveStep(draft.steps, index, -1) })}>
                  <ArrowUp className="h-4 w-4" />
                </Button>
                <Button variant="ghost" size="icon" aria-label={t('agents.moveDown')} disabled={index === draft.steps.length - 1}
                  onClick={() => setDraft({ ...draft, steps: moveStep(draft.steps, index, 1) })}>
                  <ArrowDown className="h-4 w-4" />
                </Button>
                <Button variant="ghost" size="icon" aria-label={t('common.remove')}
                  onClick={() => setDraft({ ...draft, steps: draft.steps.filter((_, i) => i !== index) })}>
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </div>
              {step.type === 'prompt' ? (
                <Textarea
                  rows={3}
                  aria-label={t('agents.stepPrompt')}
                  placeholder={t('agents.promptPlaceholder', PLACEHOLDERS)}
                  value={step.prompt}
                  onChange={(event) => setStep(index, { prompt: event.target.value })}
                />
              ) : (
                <div className="space-y-2">
                  <Select
                    value={step.tool || undefined}
                    onValueChange={(tool) =>
                      setStep(index, {
                        tool,
                        argsText: argsTemplate(tools.find((item) => item.name === tool)?.parameters),
                      })
                    }
                  >
                    <SelectTrigger aria-label={t('agents.stepTool')}>
                      <SelectValue placeholder={t('agents.chooseTool')} />
                    </SelectTrigger>
                    <SelectContent>
                      {tools.map((tool) => (
                        <SelectItem key={tool.name} value={tool.name}>
                          {tool.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Textarea
                    rows={4}
                    className="font-mono text-xs"
                    aria-label={t('agents.toolArgs')}
                    value={step.argsText}
                    onChange={(event) => setStep(index, { argsText: event.target.value })}
                  />
                </div>
              )}
            </li>
          ))}
        </ol>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => setDraft({ ...draft, steps: [...draft.steps, newStep('prompt')] })}>
            <Plus className="mr-1 h-4 w-4" />
            {t('agents.addPromptStep')}
          </Button>
          <Button variant="outline" size="sm" onClick={() => setDraft({ ...draft, steps: [...draft.steps, newStep('tool')] })}>
            <Plus className="mr-1 h-4 w-4" />
            {t('agents.addToolStep')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">{t('agents.placeholdersHint', PLACEHOLDERS)}</p>
        {problem ? <p className="text-sm text-destructive">{problem}</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onDone}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!draft.name.trim() || draft.steps.length === 0 || save.isPending}>
            {t('common.save')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

function FlowRunner({ flow, onClose }: { flow: AgentFlow; onClose: () => void }) {
  const { t } = useTranslation()
  const run = useRunAgentFlow()
  const [input, setInput] = useState('')
  const [notebookId, setNotebookId] = useState<string | null>(null)
  const [saveNote, setSaveNote] = useState(false)
  const [result, setResult] = useState<FlowRunResult | null>(null)

  const start = (approvedSteps: number[]) =>
    run.mutate(
      {
        id: flow.id,
        payload: { input, notebook_id: notebookId, approved_steps: approvedSteps, save_note: saveNote && !!notebookId },
      },
      { onSuccess: setResult }
    )

  const approvals = (result?.status === 'needs_approval' ? result.approvals : []) as {
    step: number
    tool: string
    label: string
    risk: string
    args: Record<string, unknown>
  }[]
  const outputs = (result?.outputs ?? []) as { step: number; ok: boolean; output?: string; error?: string }[]
  const attachments = (result?.attachments ?? []) as unknown as AgentAttachment[]

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('agents.runFlowTitle', { name: flow.name })}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1">
          <Label htmlFor="flow-input">{t('agents.flowInput')}</Label>
          <Textarea id="flow-input" rows={3} value={input} onChange={(event) => setInput(event.target.value)} />
        </div>
        <div className="grid items-end gap-4 sm:grid-cols-2">
          <OptionalNotebookSelect
            label={t('agents.notebook')}
            noneLabel={t('agents.noNotebook')}
            value={notebookId}
            onChange={setNotebookId}
          />
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={saveNote} disabled={!notebookId} onCheckedChange={(checked) => setSaveNote(checked === true)} />
            {t('agents.saveResultAsNote')}
          </label>
        </div>
        <div className="flex gap-2">
          <Button onClick={() => start([])} disabled={run.isPending}>
            {run.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Play className="mr-2 h-4 w-4" />}
            {t('agents.run')}
          </Button>
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
        </div>

        {approvals.length > 0 ? (
          <div className="space-y-2 rounded-md border border-warn bg-warn-tint p-3">
            <p className="text-sm font-medium">{t('agents.flowNeedsApproval')}</p>
            {approvals.map((item) => (
              <div key={item.step} className="space-y-1">
                <div className="flex items-center gap-2 text-sm">
                  <span>{t('agents.stepN', { step: item.step })}: {item.label}</span>
                  <RiskBadge risk={item.risk} />
                </div>
                <ArgsPreview args={item.args} />
              </div>
            ))}
            <Button size="sm" disabled={run.isPending} onClick={() => start(approvals.map((item) => item.step))}>
              {t('agents.approveAndRun')}
            </Button>
          </div>
        ) : null}

        {result && result.status !== 'needs_approval' ? (
          <div className="space-y-2">
            <p className={result.status === 'error' ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'}>
              {result.status === 'error' ? t('agents.flowFailed') : t('agents.flowCompleted')}
              {result.note_id ? ` ${t('agents.noteSaved')}` : ''}
            </p>
            {outputs.map((item) => (
              <div key={item.step} className="space-y-1 rounded-md border p-2">
                <div className="text-xs font-medium">{t('agents.stepN', { step: item.step })}</div>
                {item.ok ? (
                  <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words text-sm font-sans">{item.output}</pre>
                ) : (
                  <p className="text-sm text-destructive">{item.error}</p>
                )}
              </div>
            ))}
            {attachments.map((attachment, index) => (
              <AgentAttachmentView key={index} attachment={attachment} />
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

export function FlowsBuilder() {
  const { t } = useTranslation()
  const { data: flows = [], isLoading } = useAgentFlows()
  const remove = useDeleteAgentFlow()
  const [editing, setEditing] = useState<FlowDraft | null>(null)
  const [running, setRunning] = useState<AgentFlow | null>(null)
  const [deleting, setDeleting] = useState<AgentFlow | null>(null)

  if (editing) return <FlowEditor initial={editing} onDone={() => setEditing(null)} />

  return (
    <div className="space-y-4">
      {running ? <FlowRunner key={running.id} flow={running} onClose={() => setRunning(null)} /> : null}
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
          <div className="space-y-1.5">
            <CardTitle>{t('agents.flows')}</CardTitle>
            <CardDescription>{t('agents.flowsDesc')}</CardDescription>
          </div>
          <Button
            size="sm"
            onClick={() => setEditing({ name: '', description: '', model_id: null, steps: [newStep('prompt')] })}
          >
            <Plus className="mr-2 h-4 w-4" />
            {t('agents.newFlow')}
          </Button>
        </CardHeader>
        <CardContent className="space-y-2">
          {!isLoading && flows.length === 0 ? <p className="text-sm text-muted-foreground">{t('agents.noFlows')}</p> : null}
          {flows.map((flow) => (
            <div key={flow.id} className="flex items-center gap-3 rounded-md border p-3">
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{flow.name}</div>
                <div className="truncate text-xs text-muted-foreground">
                  {flow.description || t('agents.stepsCount', { count: flow.steps.length })}
                </div>
              </div>
              <Button variant="ghost" size="icon" aria-label={t('agents.run')} onClick={() => setRunning(flow)}>
                <Play className="h-4 w-4" />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t('common.edit')}
                onClick={() =>
                  setEditing({
                    id: flow.id,
                    name: flow.name,
                    description: flow.description ?? '',
                    model_id: flow.model_id,
                    steps: fromApiSteps(flow.steps as unknown as ApiFlowStep[]),
                  })
                }
              >
                <Pencil className="h-4 w-4" />
              </Button>
              <Button variant="ghost" size="icon" aria-label={t('common.delete')} onClick={() => setDeleting(flow)}>
                <Trash2 className="h-4 w-4 text-destructive" />
              </Button>
            </div>
          ))}
        </CardContent>
      </Card>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteFlowTitle')}
        description={t('agents.deleteFlowDesc', { name: deleting?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSettled: () => setDeleting(null) })}
      />
    </div>
  )
}
