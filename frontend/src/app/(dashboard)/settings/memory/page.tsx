'use client'

import { useEffect, useState } from 'react'
import { Brain, Check, Pencil, ShieldCheck, Trash2, X } from 'lucide-react'

import { AppShell } from '@/components/layout/AppShell'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Memory, MEMORY_MAX_CHARS } from '@/lib/api/memory'
import {
  useCreateMemory,
  useDeleteAllMemories,
  useDeleteMemory,
  useMemories,
  useMemorySettings,
  useUpdateMemory,
  useUpdateMemorySettings,
} from '@/lib/hooks/use-memory'
import { useTranslation } from '@/lib/hooks/use-translation'

const MAX_IN_PROMPT = 20

function MemoryRow({ memory }: { memory: Memory }) {
  const { t } = useTranslation()
  const update = useUpdateMemory()
  const remove = useDeleteMemory()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(memory.content)

  const save = () => {
    const content = draft.trim()
    if (!content || content === memory.content) {
      setEditing(false)
      return
    }
    update.mutate({ id: memory.id, data: { content } }, { onSuccess: () => setEditing(false) })
  }

  const fromChat = memory.origin && memory.origin !== 'manual'

  return (
    <li className="flex items-start gap-3 py-3" data-testid="memory-row">
      <Checkbox
        className="mt-1"
        checked={memory.enabled}
        disabled={update.isPending}
        aria-label={t('chatFeatures.memory.useMemory')}
        onCheckedChange={(checked) =>
          update.mutate({ id: memory.id, data: { enabled: checked === true } })
        }
      />
      <div className="min-w-0 flex-1">
        {editing ? (
          <Textarea
            value={draft}
            maxLength={MEMORY_MAX_CHARS}
            rows={2}
            autoFocus
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save()
              if (e.key === 'Escape') {
                setDraft(memory.content)
                setEditing(false)
              }
            }}
          />
        ) : (
          <p className={memory.enabled ? 'text-sm' : 'text-sm text-muted-foreground'}>
            {memory.content}
          </p>
        )}
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <span>
            {fromChat ? t('chatFeatures.memory.fromChat') : t('chatFeatures.memory.addedManually')}
          </span>
          {memory.created && <span>{new Date(memory.created).toLocaleDateString()}</span>}
          {!memory.enabled && <Badge variant="secondary">{t('chatFeatures.memory.paused')}</Badge>}
        </div>
      </div>
      <div className="flex shrink-0 gap-1">
        {editing ? (
          <>
            <Button size="icon" variant="ghost" onClick={save} disabled={update.isPending} aria-label={t('common.save')}>
              <Check className="size-4" />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              onClick={() => {
                setDraft(memory.content)
                setEditing(false)
              }}
              aria-label={t('common.cancel')}
            >
              <X className="size-4" />
            </Button>
          </>
        ) : (
          <Button
            size="icon"
            variant="ghost"
            onClick={() => {
              setDraft(memory.content)
              setEditing(true)
            }}
            aria-label={t('chatFeatures.memory.editMemory')}
          >
            <Pencil className="size-4" />
          </Button>
        )}
        <Button
          size="icon"
          variant="ghost"
          className="text-destructive"
          disabled={remove.isPending}
          onClick={() => remove.mutate(memory.id)}
          aria-label={t('chatFeatures.memory.deleteMemory')}
        >
          <Trash2 className="size-4" />
        </Button>
      </div>
    </li>
  )
}

/** Settings → Memory: the opt-in switch and the facts the assistant keeps. */
export default function MemorySettingsPage() {
  const { t } = useTranslation()
  const { data: settings } = useMemorySettings()
  const updateSettings = useUpdateMemorySettings()
  const create = useCreateMemory()
  const removeAll = useDeleteAllMemories()

  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [newMemory, setNewMemory] = useState('')
  const [confirmOpen, setConfirmOpen] = useState(false)
  // What the user is typing in the number field; null shows the saved value.
  const [maxDraft, setMaxDraft] = useState<string | null>(null)

  const { data: memories, isLoading } = useMemories(query)

  useEffect(() => {
    const handle = setTimeout(() => setQuery(search.trim()), 250)
    return () => clearTimeout(handle)
  }, [search])

  const saveMaxInPrompt = () => {
    if (!settings || maxDraft === null) return
    const value = Number.parseInt(maxDraft, 10)
    setMaxDraft(null)
    if (Number.isNaN(value)) return
    const clamped = Math.min(MAX_IN_PROMPT, Math.max(1, value))
    if (clamped !== settings.max_in_prompt) updateSettings.mutate({ max_in_prompt: clamped })
  }

  const addMemory = () => {
    const content = newMemory.trim()
    if (!content) return
    create.mutate(content, { onSuccess: () => setNewMemory('') })
  }

  const list = memories ?? []

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <div>
              <h1 className="flex items-center gap-2 font-display text-2xl font-bold tracking-tight">
                <Brain className="size-6 text-teal" aria-hidden="true" />
                {t('chatFeatures.memory.title')}
              </h1>
              <p className="mt-1 text-sm text-muted-foreground">{t('chatFeatures.memory.description')}</p>
            </div>

            <div className="flex items-start gap-2 rounded-md border p-3 text-sm text-muted-foreground">
              <ShieldCheck className="mt-0.5 size-4 shrink-0 text-fern" aria-hidden="true" />
              <p>{t('chatFeatures.memory.privacyNote')}</p>
            </div>

            {settings && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">{t('chatFeatures.memory.settingsTitle')}</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <label className="flex cursor-pointer items-start gap-3">
                    <Checkbox
                      className="mt-0.5"
                      checked={settings.enabled}
                      disabled={updateSettings.isPending}
                      onCheckedChange={(checked) => updateSettings.mutate({ enabled: checked === true })}
                    />
                    <span>
                      <span className="block text-sm font-medium">{t('chatFeatures.memory.enabledLabel')}</span>
                      <span className="block text-xs text-muted-foreground">{t('chatFeatures.memory.enabledHint')}</span>
                    </span>
                  </label>
                  <label className="flex cursor-pointer items-start gap-3">
                    <Checkbox
                      className="mt-0.5"
                      checked={settings.auto_capture}
                      disabled={!settings.enabled || updateSettings.isPending}
                      onCheckedChange={(checked) => updateSettings.mutate({ auto_capture: checked === true })}
                    />
                    <span>
                      <span className="block text-sm font-medium">{t('chatFeatures.memory.autoCaptureLabel')}</span>
                      <span className="block text-xs text-muted-foreground">{t('chatFeatures.memory.autoCaptureHint')}</span>
                    </span>
                  </label>
                  <div className="flex items-center gap-3 pl-7">
                    <Input
                      id="memory-max-in-prompt"
                      type="number"
                      min={1}
                      max={MAX_IN_PROMPT}
                      className="w-20"
                      value={maxDraft ?? String(settings.max_in_prompt)}
                      disabled={!settings.enabled || updateSettings.isPending}
                      onChange={(e) => setMaxDraft(e.target.value)}
                      onBlur={saveMaxInPrompt}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') saveMaxInPrompt()
                      }}
                    />
                    <label htmlFor="memory-max-in-prompt">
                      <span className="block text-sm font-medium">{t('chatFeatures.memory.maxInPromptLabel')}</span>
                      <span className="block text-xs text-muted-foreground">{t('chatFeatures.memory.maxInPromptHint')}</span>
                    </label>
                  </div>
                  {!settings.enabled && (
                    <p className="text-xs text-muted-foreground" data-testid="memory-off-notice">
                      {t('chatFeatures.memory.offNotice')}
                    </p>
                  )}
                </CardContent>
              </Card>
            )}

            <Card>
              <CardHeader>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <CardTitle className="text-base">
                      {t('chatFeatures.memory.listTitle', { count: list.length })}
                    </CardTitle>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    className="text-destructive"
                    disabled={list.length === 0 && !query}
                    onClick={() => setConfirmOpen(true)}
                  >
                    <Trash2 className="size-4" />
                    {t('chatFeatures.memory.deleteAll')}
                  </Button>
                </div>
                <CardDescription className="sr-only">{t('chatFeatures.memory.description')}</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="flex items-start gap-2">
                  <Textarea
                    value={newMemory}
                    maxLength={MEMORY_MAX_CHARS}
                    rows={2}
                    placeholder={t('chatFeatures.memory.addPlaceholder')}
                    aria-label={t('chatFeatures.memory.addPlaceholder')}
                    onChange={(e) => setNewMemory(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) addMemory()
                    }}
                  />
                  <Button onClick={addMemory} disabled={!newMemory.trim() || create.isPending}>
                    {t('common.add')}
                  </Button>
                </div>
                <Input
                  type="search"
                  value={search}
                  placeholder={t('chatFeatures.memory.searchPlaceholder')}
                  aria-label={t('chatFeatures.memory.searchPlaceholder')}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {isLoading ? (
                  <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
                ) : list.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    {query ? t('chatFeatures.memory.emptySearch') : t('chatFeatures.memory.empty')}
                  </p>
                ) : (
                  <ul className="divide-y">
                    {list.map((memory) => (
                      <MemoryRow key={`${memory.id}:${memory.updated ?? ''}`} memory={memory} />
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        title={t('chatFeatures.memory.deleteAllTitle')}
        description={t('chatFeatures.memory.deleteAllDescription')}
        confirmText={t('chatFeatures.memory.deleteAll')}
        confirmVariant="destructive"
        isLoading={removeAll.isPending}
        onConfirm={() => removeAll.mutate(undefined, { onSuccess: () => setConfirmOpen(false) })}
      />
    </AppShell>
  )
}
