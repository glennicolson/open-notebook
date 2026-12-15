'use client'

import { useState } from 'react'
import { Pencil, Plus, RefreshCw, Trash2, Undo2 } from 'lucide-react'

import { formatWhen } from '@/components/agents/shared'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import type { McpServer } from '@/lib/api/agents'
import {
  useCreateMcpServer,
  useDeleteMcpServer,
  useMcpPolicy,
  useMcpServers,
  useRefreshMcpServer,
  useUpdateMcpServer,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'

type Transport = 'stdio' | 'http' | 'sse'

interface ServerDraft {
  name: string
  transport: Transport
  command: string
  argsText: string
  url: string
  secrets: { key: string; value: string; remove?: boolean }[]
}

function ServerDialog({ server, onClose }: { server: McpServer | null; onClose: () => void }) {
  const { t } = useTranslation()
  const { data: policy } = useMcpPolicy()
  const create = useCreateMcpServer()
  const update = useUpdateMcpServer()
  const [draft, setDraft] = useState<ServerDraft>(() => ({
    name: server?.name ?? '',
    transport: server?.transport ?? 'http',
    command: server?.command ?? '',
    argsText: (server?.args ?? []).join('\n'),
    url: server?.url ?? '',
    secrets: (server?.secret_names ?? []).map((key) => ({ key, value: '' })),
  }))
  const set = (patch: Partial<ServerDraft>) => setDraft((current) => ({ ...current, ...patch }))
  const allowed = policy?.allowed_commands ?? []
  const stdio = draft.transport === 'stdio'
  const pending = create.isPending || update.isPending

  const submit = () => {
    const args = draft.argsText.split('\n').map((item) => item.trim()).filter(Boolean)
    // Saved secrets left blank are kept; typed values replace them; saved
    // ones marked for removal are sent empty, which deletes them.
    const secrets = Object.fromEntries(
      draft.secrets
        .filter((item) => item.key.trim() && (item.value || item.remove))
        .map((item) => [item.key.trim(), item.remove ? '' : item.value])
    )
    const common = {
      name: draft.name.trim(),
      transport: draft.transport,
      command: stdio ? draft.command.trim() || null : null,
      args: stdio ? args : [],
      url: stdio ? null : draft.url.trim() || null,
      secrets,
    }
    if (server) {
      update.mutate({ id: server.id, payload: common }, { onSuccess: onClose })
    } else {
      create.mutate(common, { onSuccess: onClose })
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{server ? t('agents.editMcpServer') : t('agents.addMcpServer')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="mcp-name">{t('common.name')}</Label>
            <Input id="mcp-name" value={draft.name} onChange={(event) => set({ name: event.target.value })} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="mcp-transport">{t('agents.transport')}</Label>
            <Select value={draft.transport} onValueChange={(value) => set({ transport: value as Transport })}>
              <SelectTrigger id="mcp-transport">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="http">{t('agents.transportHttp')}</SelectItem>
                <SelectItem value="sse">{t('agents.transportSse')}</SelectItem>
                <SelectItem value="stdio">{t('agents.transportStdio')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          {stdio ? (
            <>
              <div className="space-y-1">
                <Label htmlFor="mcp-command">{t('agents.command')}</Label>
                {allowed.length ? (
                  <Select value={draft.command || undefined} onValueChange={(command) => set({ command })}>
                    <SelectTrigger id="mcp-command">
                      <SelectValue placeholder={t('agents.chooseCommand')} />
                    </SelectTrigger>
                    <SelectContent>
                      {allowed.map((command) => (
                        <SelectItem key={command} value={command}>
                          {command}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : (
                  <p className="rounded-md bg-warn-tint p-2 text-xs">
                    {t('agents.noStdioCommands', { envVar: policy?.env_var ?? '' })}
                  </p>
                )}
              </div>
              <div className="space-y-1">
                <Label htmlFor="mcp-args">{t('agents.commandArgs')}</Label>
                <Textarea id="mcp-args" rows={3} className="font-mono text-xs" value={draft.argsText}
                  onChange={(event) => set({ argsText: event.target.value })} />
                <p className="text-xs text-muted-foreground">{t('agents.commandArgsHint')}</p>
              </div>
            </>
          ) : (
            <div className="space-y-1">
              <Label htmlFor="mcp-url">{t('agents.serverUrl')}</Label>
              <Input id="mcp-url" type="url" placeholder="https://mcp.example.com/mcp" value={draft.url}
                onChange={(event) => set({ url: event.target.value })} />
            </div>
          )}
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{stdio ? t('agents.secretsEnv') : t('agents.secretsHeaders')}</legend>
            <p className="text-xs text-muted-foreground">{t('agents.secretsHint')}</p>
            {draft.secrets.map((item, index) => {
              const saved = !!server?.secret_names.includes(item.key)
              const setRemove = (remove: boolean) =>
                set({
                  secrets: draft.secrets.map((row, i) => (i === index ? { ...row, value: '', remove } : row)),
                })
              return (
                <div key={index} className={`flex gap-2 ${item.remove ? 'opacity-60' : ''}`}>
                  <Input
                    className="w-2/5 font-mono text-xs"
                    aria-label={t('agents.secretName')}
                    placeholder={stdio ? 'API_KEY' : 'Authorization'}
                    value={item.key}
                    disabled={saved}
                    onChange={(event) =>
                      set({ secrets: draft.secrets.map((row, i) => (i === index ? { ...row, key: event.target.value } : row)) })
                    }
                  />
                  <Input
                    type="password"
                    autoComplete="off"
                    aria-label={t('agents.secretValue')}
                    placeholder={item.remove ? t('agents.secretWillBeRemoved') : saved ? t('agents.keySaved') : ''}
                    disabled={item.remove}
                    value={item.value}
                    onChange={(event) =>
                      set({ secrets: draft.secrets.map((row, i) => (i === index ? { ...row, value: event.target.value } : row)) })
                    }
                  />
                  {!saved ? (
                    <Button variant="ghost" size="icon" aria-label={t('common.remove')}
                      onClick={() => set({ secrets: draft.secrets.filter((_, i) => i !== index) })}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  ) : item.remove ? (
                    <Button variant="ghost" size="icon" aria-label={t('agents.keepSecret', { name: item.key })}
                      onClick={() => setRemove(false)}>
                      <Undo2 className="h-4 w-4" />
                    </Button>
                  ) : (
                    <Button variant="ghost" size="icon" aria-label={t('agents.removeSecret', { name: item.key })}
                      onClick={() => setRemove(true)}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  )}
                </div>
              )
            })}
            <Button variant="outline" size="sm" onClick={() => set({ secrets: [...draft.secrets, { key: '', value: '' }] })}>
              <Plus className="mr-1 h-4 w-4" />
              {t('agents.addSecret')}
            </Button>
          </fieldset>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!draft.name.trim() || pending || (stdio ? !draft.command : !draft.url.trim())}>
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Outside tool servers the agent can call over MCP. */
export function McpServersCard() {
  const { t } = useTranslation()
  const { data: servers = [] } = useMcpServers()
  const update = useUpdateMcpServer()
  const refresh = useRefreshMcpServer()
  const remove = useDeleteMcpServer()
  const [editing, setEditing] = useState<McpServer | 'new' | null>(null)
  const [deleting, setDeleting] = useState<McpServer | null>(null)

  const setTool = (server: McpServer, tool: string, on: boolean) => {
    const enabled = server.tools.filter((item) => item.enabled).map((item) => item.name)
    update.mutate({
      id: server.id,
      payload: { enabled_tools: on ? [...enabled, tool] : enabled.filter((name) => name !== tool) },
    })
  }

  return (
    <Card className="mt-6">
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>{t('agents.mcpTitle')}</CardTitle>
          <CardDescription>{t('agents.mcpDesc')}</CardDescription>
        </div>
        <Button size="sm" onClick={() => setEditing('new')}>
          <Plus className="mr-2 h-4 w-4" />
          {t('agents.addMcpServer')}
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        {servers.length === 0 ? <p className="text-sm text-muted-foreground">{t('agents.noMcpServers')}</p> : null}
        {servers.map((server) => (
          <div key={server.id} className="space-y-2 rounded-md border p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Checkbox
                checked={server.enabled}
                aria-label={t('agents.enabled')}
                onCheckedChange={(checked) => update.mutate({ id: server.id, payload: { enabled: checked === true } })}
              />
              <span className="font-medium">{server.name}</span>
              <Badge variant="secondary">{server.transport}</Badge>
              <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
                {server.transport === 'stdio' ? [server.command, ...server.args].join(' ') : server.url}
              </span>
              <Button variant="ghost" size="icon" aria-label={t('agents.refreshTools')}
                disabled={refresh.isPending} onClick={() => refresh.mutate(server.id)}>
                <RefreshCw className="h-4 w-4" />
              </Button>
              <Button variant="ghost" size="icon" aria-label={t('common.edit')} onClick={() => setEditing(server)}>
                <Pencil className="h-4 w-4" />
              </Button>
              <Button variant="ghost" size="icon" aria-label={t('common.delete')} onClick={() => setDeleting(server)}>
                <Trash2 className="h-4 w-4 text-destructive" />
              </Button>
            </div>
            {server.last_error ? <p className="text-xs text-destructive">{server.last_error}</p> : null}
            {server.tools.length ? (
              <div className="grid gap-1 sm:grid-cols-2">
                {server.tools.map((tool) => (
                  <label key={tool.name} className="flex items-center gap-2 text-sm" title={tool.description}>
                    <Checkbox checked={tool.enabled} onCheckedChange={(checked) => setTool(server, tool.name, checked === true)} />
                    <span className="truncate font-mono text-xs">{tool.name}</span>
                  </label>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">{t('agents.noMcpTools')}</p>
            )}
            {server.last_listed_at ? (
              <p className="text-xs text-muted-foreground">
                {t('agents.toolsListedAt', { when: formatWhen(server.last_listed_at) })}
              </p>
            ) : null}
          </div>
        ))}
      </CardContent>
      {editing ? (
        <ServerDialog server={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteMcpTitle')}
        description={t('agents.deleteMcpDesc', { name: deleting?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSettled: () => setDeleting(null) })}
      />
    </Card>
  )
}
