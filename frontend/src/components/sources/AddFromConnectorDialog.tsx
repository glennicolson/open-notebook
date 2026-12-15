'use client'

import { useMemo, useState } from 'react'
import Link from 'next/link'
import { ChevronRight, Folder, FileText, Loader2, RefreshCw, Search, Trash2 } from 'lucide-react'

import { ConnectorFieldInput } from '@/components/connectors/ConnectorFieldInput'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  useBrowseConnector,
  useConnectorSyncs,
  useConnectorTypes,
  useConnectors,
  useCreateConnectorSync,
  useDeleteConnectorSync,
  useRunConnectorSync,
} from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDateTime } from '@/lib/utils/date-locale'
import {
  FieldValues,
  buildSelection,
  initialFieldValue,
  statusKey,
  togglePick,
} from '@/lib/utils/sources-batch'

interface AddFromConnectorDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

const MIN_INTERVAL = 5
const MAX_INTERVAL = 43200

/** Add sources from a connected service, and manage the notebook's syncs. */
export function AddFromConnectorDialog({ open, onOpenChange, notebookId }: AddFromConnectorDialogProps) {
  const { t, language } = useTranslation()
  const { data: connectors = [] } = useConnectors()
  const { data: types = [] } = useConnectorTypes()
  const { data: syncs = [] } = useConnectorSyncs(notebookId, open)
  const createSync = useCreateConnectorSync(notebookId)
  const runSync = useRunConnectorSync(notebookId)
  const deleteSync = useDeleteConnectorSync(notebookId)

  const [connectorId, setConnectorId] = useState('')
  const [path, setPath] = useState<{ id: string; title: string }[]>([])
  const [queryDraft, setQueryDraft] = useState('')
  const [query, setQuery] = useState('')
  const [picks, setPicks] = useState<Record<string, string[]>>({})
  const [pickedTitles, setPickedTitles] = useState<Record<string, string>>({})
  const [values, setValues] = useState<FieldValues>({})
  const [name, setName] = useState('')
  const [autoSync, setAutoSync] = useState(true)
  const [interval, setIntervalMinutes] = useState(360)

  const connector = connectors.find((item) => item.id === connectorId)
  const type = types.find((item) => item.type === connector?.type)
  const parent = path.length > 0 ? path[path.length - 1].id : ''
  const browse = useBrowseConnector(open ? connectorId : '', parent, query)
  const pickedCount = useMemo(
    () => Object.values(picks).reduce((total, ids) => total + ids.length, 0),
    [picks]
  )

  const chooseConnector = (id: string) => {
    setConnectorId(id)
    setPath([])
    setQuery('')
    setQueryDraft('')
    setPicks({})
    setPickedTitles({})
    const nextType = types.find((item) => item.type === connectors.find((c) => c.id === id)?.type)
    const initial: FieldValues = {}
    for (const spec of nextType?.selection_fields ?? []) initial[spec.name] = initialFieldValue(spec)
    setValues(initial)
  }

  const intervalValid = Number.isInteger(interval) && interval >= MIN_INTERVAL && interval <= MAX_INTERVAL

  const submit = () => {
    if (!connector || !type || (autoSync && !intervalValid)) return
    createSync.mutate(
      {
        connector_id: connector.id,
        name: name.trim(),
        selection: buildSelection(type.selection_fields, values, picks),
        auto_sync: autoSync,
        interval_minutes: intervalValid ? interval : 360,
        run_now: true,
      },
      {
        onSuccess: () => {
          setPicks({})
          setPickedTitles({})
          setName('')
        },
      }
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('sourcesBatch.fromConnectorTitle')}</DialogTitle>
          <DialogDescription>{t('sourcesBatch.fromConnectorDesc')}</DialogDescription>
        </DialogHeader>

        <Tabs defaultValue="add">
          <TabsList>
            <TabsTrigger value="add">{t('sourcesBatch.newSync')}</TabsTrigger>
            <TabsTrigger value="syncs">
              {t('sourcesBatch.notebookSyncs')} {syncs.length > 0 ? `(${syncs.length})` : ''}
            </TabsTrigger>
          </TabsList>

          <TabsContent value="add" className="mt-4 space-y-4">
            {connectors.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                {t('sourcesBatch.noConnectorsYet')}{' '}
                <Link href="/settings/connectors" className="text-primary underline underline-offset-2">
                  {t('sourcesBatch.pageTitle')}
                </Link>
              </p>
            ) : (
              <div className="space-y-1">
                <Label htmlFor="sync-connector">{t('sourcesBatch.chooseConnector')}</Label>
                <Select value={connectorId} onValueChange={chooseConnector}>
                  <SelectTrigger id="sync-connector">
                    <SelectValue placeholder={t('sourcesBatch.chooseConnector')} />
                  </SelectTrigger>
                  <SelectContent>
                    {connectors.map((item) => (
                      <SelectItem key={item.id} value={item.id}>
                        {item.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            {connector && type && (
              <>
                <div className="space-y-2 rounded-md border border-border p-3">
                  <div className="flex flex-wrap items-center gap-1 text-sm">
                    <button
                      type="button"
                      className="text-primary hover:underline"
                      onClick={() => setPath([])}
                    >
                      {connector.name}
                    </button>
                    {path.map((crumb, index) => (
                      <span key={crumb.id} className="flex items-center gap-1">
                        <ChevronRight className="h-3 w-3 text-muted-foreground" />
                        <button
                          type="button"
                          className="text-primary hover:underline"
                          onClick={() => setPath(path.slice(0, index + 1))}
                        >
                          {crumb.title}
                        </button>
                      </span>
                    ))}
                  </div>
                  <form
                    className="flex gap-2"
                    onSubmit={(event) => {
                      event.preventDefault()
                      setQuery(queryDraft.trim())
                    }}
                  >
                    <Input
                      aria-label={t('sourcesBatch.searchConnector')}
                      placeholder={t('sourcesBatch.searchConnector')}
                      value={queryDraft}
                      onChange={(event) => setQueryDraft(event.target.value)}
                    />
                    <Button type="submit" variant="outline" size="icon" aria-label={t('common.search')}>
                      <Search className="h-4 w-4" />
                    </Button>
                  </form>
                  <div className="max-h-64 overflow-y-auto" data-testid="connector-browser">
                    {browse.isLoading ? (
                      <div className="flex justify-center py-4">
                        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                      </div>
                    ) : browse.isError ? (
                      <p className="py-2 text-sm text-destructive">{t('sourcesBatch.browseFailed')}</p>
                    ) : (browse.data ?? []).length === 0 ? (
                      <p className="py-2 text-sm text-muted-foreground">{t('sourcesBatch.browseEmpty')}</p>
                    ) : (
                      <ul className="divide-y divide-border">
                        {(browse.data ?? []).map((entry) => {
                          const key = entry.selectable_as
                          const checked = key ? (picks[key] ?? []).includes(entry.id) : false
                          return (
                            <li key={entry.id} className="flex items-center gap-2 py-1.5">
                              {key ? (
                                <Checkbox
                                  aria-label={entry.title}
                                  checked={checked}
                                  onCheckedChange={(value) => {
                                    setPicks((current) => togglePick(current, key, entry.id, value === true))
                                    setPickedTitles((current) => ({ ...current, [entry.id]: entry.title }))
                                  }}
                                />
                              ) : (
                                <span className="w-4" />
                              )}
                              {entry.has_children ? (
                                <Folder className="h-4 w-4 shrink-0 text-muted-foreground" />
                              ) : (
                                <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                              )}
                              {entry.has_children ? (
                                <button
                                  type="button"
                                  className="min-w-0 flex-1 truncate text-left text-sm hover:underline"
                                  onClick={() => {
                                    setPath([...path, { id: entry.id, title: entry.title }])
                                    setQuery('')
                                    setQueryDraft('')
                                  }}
                                >
                                  {entry.title}
                                </button>
                              ) : (
                                <span className="min-w-0 flex-1 truncate text-sm">{entry.title}</span>
                              )}
                              {entry.detail && (
                                <span className="shrink-0 text-xs text-muted-foreground">{entry.detail}</span>
                              )}
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </div>
                  {pickedCount > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {Object.entries(picks).flatMap(([key, ids]) =>
                        ids.map((id) => (
                          <Badge key={`${key}-${id}`} variant="secondary">
                            {pickedTitles[id] ?? id}
                          </Badge>
                        ))
                      )}
                    </div>
                  )}
                </div>

                {type.selection_fields.map((spec) => (
                  <ConnectorFieldInput
                    key={spec.name}
                    spec={spec}
                    idPrefix="sync-selection"
                    value={values[spec.name]}
                    onChange={(value) => setValues((current) => ({ ...current, [spec.name]: value }))}
                  />
                ))}

                <div className="space-y-1">
                  <Label htmlFor="sync-name">{t('sourcesBatch.syncName')}</Label>
                  <Input
                    id="sync-name"
                    value={name}
                    placeholder={connector.name}
                    onChange={(event) => setName(event.target.value)}
                  />
                </div>

                <div className="flex flex-wrap items-end gap-4">
                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="sync-auto"
                      checked={autoSync}
                      onCheckedChange={(checked) => setAutoSync(checked === true)}
                    />
                    <Label htmlFor="sync-auto">{t('sourcesBatch.autoSync')}</Label>
                  </div>
                  {autoSync && (
                    <div className="space-y-1">
                      <Label htmlFor="sync-interval">{t('sourcesBatch.syncInterval')}</Label>
                      <Input
                        id="sync-interval"
                        type="number"
                        min={MIN_INTERVAL}
                        max={MAX_INTERVAL}
                        className="w-32"
                        value={Number.isNaN(interval) ? '' : interval}
                        onChange={(event) => setIntervalMinutes(Number.parseInt(event.target.value, 10))}
                      />
                    </div>
                  )}
                </div>
                {autoSync && !intervalValid && (
                  <p className="text-xs text-destructive">
                    {t('sourcesBatch.syncIntervalRange', { min: MIN_INTERVAL, max: MAX_INTERVAL })}
                  </p>
                )}
              </>
            )}
          </TabsContent>

          <TabsContent value="syncs" className="mt-4 space-y-2">
            {syncs.length === 0 && (
              <p className="text-sm text-muted-foreground">{t('sourcesBatch.noSyncs')}</p>
            )}
            {syncs.map((sync) => {
              const key = statusKey(sync.last_status)
              return (
                <div key={sync.id} className="space-y-1 rounded-md border border-border p-3" data-testid="sync-row">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{sync.name}</span>
                    <Badge variant={sync.last_status === 'error' ? 'destructive' : 'secondary'}>
                      {key ? t(key) : sync.last_status}
                    </Badge>
                    <span className="text-xs text-muted-foreground">
                      {sync.auto_sync
                        ? t('sourcesBatch.everyMinutes', { minutes: sync.interval_minutes })
                        : t('sourcesBatch.manualOnly')}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {sync.last_sync_at
                      ? t('sourcesBatch.syncStats', {
                          when: formatDateTime(sync.last_sync_at, language),
                          added: sync.last_added ?? 0,
                          updated: sync.last_updated ?? 0,
                          total: sync.total_added ?? 0,
                        })
                      : t('sourcesBatch.neverSynced')}
                  </p>
                  {sync.last_error && <p className="text-xs text-destructive break-words">{sync.last_error}</p>}
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => runSync.mutate(sync.id)}
                      disabled={runSync.isPending}
                    >
                      <RefreshCw className="mr-2 h-4 w-4" />
                      {t('sourcesBatch.syncNow')}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="text-destructive"
                      onClick={() => deleteSync.mutate(sync.id)}
                      disabled={deleteSync.isPending}
                    >
                      <Trash2 className="mr-2 h-4 w-4" />
                      {t('common.delete')}
                    </Button>
                  </div>
                </div>
              )
            })}
          </TabsContent>
        </Tabs>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.close')}
          </Button>
          <Button
            type="button"
            onClick={submit}
            disabled={!connector || !type || createSync.isPending || (autoSync && !intervalValid)}
          >
            {createSync.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('sourcesBatch.addSync')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
