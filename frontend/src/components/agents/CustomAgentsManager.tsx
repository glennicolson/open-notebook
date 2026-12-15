'use client'

import { useRef, useState } from 'react'
import { Download, Pencil, Plus, Trash2, Upload } from 'lucide-react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { agentsApi, type CustomAgent, type CustomAgentInput } from '@/lib/api/agents'
import {
  serverDetail,
  useAgentTools,
  useCustomAgents,
  useDeleteCustomAgent,
  useImportCustomAgent,
  useSaveCustomAgent,
} from '@/lib/hooks/use-agents'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { SharingControls } from '@/components/collab/library/SharingControls'
import { canChangeItem } from '@/lib/types/shared-library'
import { downloadBlob, OptionalModelSelect, RiskBadge } from './shared'

const EMPTY: CustomAgentInput = {
  name: '',
  description: '',
  instructions: '',
  model_id: null,
  allowed_tools: [],
  notebook_ids: [],
  max_steps: 8,
}

function toggle(list: string[], value: string, on: boolean) {
  return on ? Array.from(new Set([...list, value])) : list.filter((item) => item !== value)
}

function AgentEditor({
  initial,
  onClose,
}: {
  initial: { id?: string; payload: CustomAgentInput }
  onClose: () => void
}) {
  const { t } = useTranslation()
  const { data: tools = [] } = useAgentTools()
  const { data: notebooks = [] } = useNotebooks(false)
  const save = useSaveCustomAgent()
  const [draft, setDraft] = useState<CustomAgentInput>(initial.payload)
  const set = (patch: Partial<CustomAgentInput>) => setDraft((current) => ({ ...current, ...patch }))
  const allowed = draft.allowed_tools ?? []
  const scoped = draft.notebook_ids ?? []
  const steps = Math.min(20, Math.max(1, Number(draft.max_steps) || 8))

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{initial.id ? t('agents.editAgent') : t('agents.newAgent')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="agent-name">{t('common.name')}</Label>
            <Input id="agent-name" value={draft.name ?? ''} onChange={(event) => set({ name: event.target.value })} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="agent-description">{t('common.description')}</Label>
            <Input
              id="agent-description"
              value={draft.description ?? ''}
              onChange={(event) => set({ description: event.target.value })}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="agent-instructions">{t('agents.instructions')}</Label>
            <Textarea
              id="agent-instructions"
              rows={6}
              value={draft.instructions ?? ''}
              placeholder={t('agents.instructionsPlaceholder')}
              onChange={(event) => set({ instructions: event.target.value })}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <OptionalModelSelect
              label={t('agents.model')}
              noneLabel={t('agents.defaultModel')}
              value={draft.model_id}
              onChange={(model_id) => set({ model_id })}
            />
            <div className="space-y-1">
              <Label htmlFor="agent-steps">{t('agents.maxSteps')}</Label>
              <Input
                id="agent-steps"
                type="number"
                min={1}
                max={20}
                value={steps}
                onChange={(event) => set({ max_steps: Number(event.target.value) })}
              />
            </div>
          </div>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('agents.allowedTools')}</legend>
            <p className="text-xs text-muted-foreground">{t('agents.allowedToolsHint')}</p>
            <div className="grid max-h-56 gap-2 overflow-y-auto sm:grid-cols-2">
              {tools.map((tool) => (
                <label key={tool.name} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={allowed.includes(tool.name)}
                    onCheckedChange={(checked) => set({ allowed_tools: toggle(allowed, tool.name, checked === true) })}
                  />
                  <span className="flex-1 truncate">{tool.label}</span>
                  <RiskBadge risk={tool.risk} />
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('agents.agentNotebooks')}</legend>
            <p className="text-xs text-muted-foreground">{t('agents.agentNotebooksHint')}</p>
            <div className="grid max-h-40 gap-2 overflow-y-auto sm:grid-cols-2">
              {notebooks.map((notebook) => (
                <label key={notebook.id} className="flex min-w-0 items-center gap-2 text-sm">
                  <Checkbox
                    checked={scoped.includes(notebook.id)}
                    onCheckedChange={(checked) => set({ notebook_ids: toggle(scoped, notebook.id, checked === true) })}
                  />
                  <span className="truncate">{notebook.name}</span>
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button
            disabled={!draft.name?.trim() || save.isPending}
            onClick={() =>
              save.mutate(
                { id: initial.id, payload: { ...draft, name: draft.name?.trim(), max_steps: steps } },
                { onSuccess: onClose }
              )
            }
          >
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function CustomAgentsManager() {
  const { t } = useTranslation()
  const { data: agents = [], isLoading } = useCustomAgents()
  const remove = useDeleteCustomAgent()
  const importAgent = useImportCustomAgent()
  const [editing, setEditing] = useState<{ id?: string; payload: CustomAgentInput } | null>(null)
  const [deleting, setDeleting] = useState<CustomAgent | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const exportAgent = async (agent: CustomAgent) => {
    try {
      const document = await agentsApi.exportAgent(agent.id)
      const slug = agent.name.replace(/[^\w-]+/g, '-').toLowerCase() || 'agent'
      downloadBlob(JSON.stringify(document, null, 2), `${slug}.agent.json`, 'application/json')
    } catch (error) {
      toast.error(serverDetail(error) || t('agents.exportFailed'))
    }
  }

  const onImportFile = async (file: File | undefined) => {
    if (!file) return
    try {
      const parsed = JSON.parse(await file.text())
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('shape')
      importAgent.mutate(parsed as Record<string, unknown>)
    } catch {
      toast.error(t('agents.importInvalid'))
    }
  }

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>{t('agents.customAgents')}</CardTitle>
          <CardDescription>{t('agents.customAgentsDesc')}</CardDescription>
        </div>
        <div className="flex gap-2">
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            className="hidden"
            onChange={(event) => {
              void onImportFile(event.target.files?.[0])
              event.target.value = ''
            }}
          />
          <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()}>
            <Upload className="mr-2 h-4 w-4" />
            {t('agents.import')}
          </Button>
          <Button size="sm" onClick={() => setEditing({ payload: { ...EMPTY } })}>
            <Plus className="mr-2 h-4 w-4" />
            {t('agents.newAgent')}
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        {!isLoading && agents.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('agents.noAgents')}</p>
        ) : null}
        {agents.map((agent) => (
          <div key={agent.id} className="flex flex-wrap items-center gap-3 rounded-md border p-3">
            <div className="min-w-0 flex-1">
              <div className="truncate font-medium">{agent.name}</div>
              <div className="truncate text-xs text-muted-foreground">
                {agent.description || t('agents.toolCount', { count: agent.allowed_tools.length })}
              </div>
              <SharingControls kind="agents" item={agent} name={agent.name} className="mt-2" />
            </div>
            <Button variant="ghost" size="icon" aria-label={t('agents.export')} onClick={() => void exportAgent(agent)}>
              <Download className="h-4 w-4" />
            </Button>
            {canChangeItem(agent) && (
            <>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t('common.edit')}
              onClick={() =>
                setEditing({
                  id: agent.id,
                  payload: {
                    name: agent.name,
                    description: agent.description ?? '',
                    instructions: agent.instructions,
                    model_id: agent.model_id,
                    allowed_tools: agent.allowed_tools,
                    notebook_ids: agent.notebook_ids,
                    max_steps: agent.max_steps,
                  },
                })
              }
            >
              <Pencil className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('common.delete')} onClick={() => setDeleting(agent)}>
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
            </>
            )}
          </div>
        ))}
      </CardContent>
      {editing ? <AgentEditor initial={editing} onClose={() => setEditing(null)} /> : null}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteAgentTitle')}
        description={t('agents.deleteAgentDesc', { name: deleting?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSettled: () => setDeleting(null) })}
      />
    </Card>
  )
}
