'use client'

import { useMemo, useState } from 'react'
import { AlertTriangle, Check, Copy, Loader2, RefreshCw, Rss, Trash2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
import {
  useCreatePodcastFeed,
  usePodcastFeeds,
  useRevokePodcastFeed,
  useRotatePodcastFeed,
} from '@/lib/hooks/use-living'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'

const ALL = 'all'

interface SubscribeFeedDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function SubscribeFeedDialog({ open, onOpenChange }: SubscribeFeedDialogProps) {
  const { t, language } = useTranslation()
  const [scope, setScope] = useState<string>(ALL)
  // The link is only known right after it is created or replaced: the server
  // keeps a hash, not the link itself.
  const [links, setLinks] = useState<Record<string, string>>({})
  const [copied, setCopied] = useState(false)
  const [confirm, setConfirm] = useState<'rotate' | 'revoke' | null>(null)

  const { data: feeds = [], isLoading } = usePodcastFeeds(open)
  const { data: notebooks = [] } = useNotebooks(false)
  const createFeed = useCreatePodcastFeed()
  const rotateFeed = useRotatePodcastFeed()
  const revokeFeed = useRevokePodcastFeed()

  const feed = useMemo(() => feeds.find((item) => item.scope === scope), [feeds, scope])
  const link = links[scope]
  const busy = createFeed.isPending || rotateFeed.isPending || revokeFeed.isPending

  const remember = (url?: string | null) => {
    if (url) {
      setLinks((current) => ({ ...current, [scope]: url }))
      setCopied(false)
    }
  }

  const handleCreate = () => {
    createFeed.mutate(scope === ALL ? null : scope, { onSuccess: (data) => remember(data.url) })
  }

  const handleConfirm = () => {
    if (!feed) return
    if (confirm === 'rotate') {
      rotateFeed.mutate(feed.id, { onSuccess: (data) => remember(data.url) })
    } else if (confirm === 'revoke') {
      revokeFeed.mutate(feed.id, {
        onSuccess: () =>
          setLinks((current) => {
            const next = { ...current }
            delete next[scope]
            return next
          }),
      })
    }
    setConfirm(null)
  }

  const handleCopy = async () => {
    if (!link) return
    try {
      await navigator.clipboard.writeText(link)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Rss className="h-5 w-5" />
              {t('podcastFeed.title')}
            </DialogTitle>
            <DialogDescription>{t('podcastFeed.description')}</DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <Alert className="bg-warn-tint text-warn border-warn/30">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>{t('podcastFeed.warningTitle')}</AlertTitle>
              <AlertDescription>{t('podcastFeed.warning')}</AlertDescription>
            </Alert>

            <div className="space-y-2">
              <Label htmlFor="podcast-feed-scope">{t('podcastFeed.scopeLabel')}</Label>
              <Select value={scope} onValueChange={(value) => { setScope(value); setCopied(false) }}>
                <SelectTrigger id="podcast-feed-scope" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL}>{t('podcastFeed.scopeAll')}</SelectItem>
                  {notebooks.map((notebook) => (
                    <SelectItem key={notebook.id} value={notebook.id}>
                      {notebook.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">
                {scope === ALL ? t('podcastFeed.scopeAllHint') : t('podcastFeed.scopeNotebookHint')}
              </p>
            </div>

            {isLoading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                {t('common.loading')}
              </div>
            ) : link ? (
              <div className="space-y-2">
                <Label htmlFor="podcast-feed-url">{t('podcastFeed.urlLabel')}</Label>
                <div className="flex gap-2">
                  <Input
                    id="podcast-feed-url"
                    readOnly
                    value={link}
                    className="font-mono text-xs"
                    onFocus={(event) => event.currentTarget.select()}
                  />
                  <Button type="button" variant="outline" onClick={handleCopy}>
                    {copied ? <Check className="h-4 w-4 mr-2" /> : <Copy className="h-4 w-4 mr-2" />}
                    {copied ? t('podcastFeed.copied') : t('podcastFeed.copy')}
                  </Button>
                </div>
                <p className="text-xs text-muted-foreground">{t('podcastFeed.copyNow')}</p>
              </div>
            ) : feed ? (
              <div className="rounded-md border p-3 text-sm space-y-1">
                <p>{t('podcastFeed.activeLink', { hint: feed.token_hint })}</p>
                <p className="text-xs text-muted-foreground">
                  {feed.last_accessed
                    ? t('podcastFeed.lastFetched', {
                        when: new Date(feed.last_accessed).toLocaleString(language),
                      })
                    : t('podcastFeed.neverFetched')}
                </p>
                <p className="text-xs text-muted-foreground">{t('podcastFeed.cannotShowAgain')}</p>
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">{t('podcastFeed.noLink')}</p>
            )}

            <div className="flex flex-wrap gap-2">
              {!feed ? (
                <Button type="button" onClick={handleCreate} disabled={busy || isLoading}>
                  {createFeed.isPending ? (
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  ) : (
                    <Rss className="h-4 w-4 mr-2" />
                  )}
                  {t('podcastFeed.create')}
                </Button>
              ) : (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setConfirm('rotate')}
                    disabled={busy}
                  >
                    <RefreshCw className="h-4 w-4 mr-2" />
                    {t('podcastFeed.rotate')}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    className="text-destructive"
                    onClick={() => setConfirm('revoke')}
                    disabled={busy}
                  >
                    <Trash2 className="h-4 w-4 mr-2" />
                    {t('podcastFeed.revoke')}
                  </Button>
                </>
              )}
            </div>

            <p className="text-xs text-muted-foreground">{t('podcastFeed.howTo')}</p>
          </div>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(next) => { if (!next) setConfirm(null) }}
        title={confirm === 'revoke' ? t('podcastFeed.revokeConfirmTitle') : t('podcastFeed.rotateConfirmTitle')}
        description={confirm === 'revoke' ? t('podcastFeed.revokeConfirmDesc') : t('podcastFeed.rotateConfirmDesc')}
        confirmText={confirm === 'revoke' ? t('podcastFeed.revoke') : t('podcastFeed.rotate')}
        confirmVariant={confirm === 'revoke' ? 'destructive' : 'default'}
        onConfirm={handleConfirm}
      />
    </>
  )
}
