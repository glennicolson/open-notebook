'use client'

import { useState } from 'react'
import { Copy, LayoutGrid } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import {
  useNotebookGalleryStatus,
  usePublishToGallery,
  useSetFeatured,
  useUnpublishFromGallery,
} from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'
import { DuplicateNotebookDialog } from './DuplicateNotebookDialog'

interface NotebookRef {
  id: string
  name: string
  description?: string | null
}

/** Owner controls: feature for everyone signed in, publish to the public gallery. */
export function NotebookGalleryDialog({
  notebook,
  open,
  onOpenChange,
}: {
  notebook: NotebookRef
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation()
  const { multiUser } = useAccountRole()
  const { data: status } = useNotebookGalleryStatus(open ? notebook.id : '')
  const setFeatured = useSetFeatured(notebook.id)
  const publish = usePublishToGallery(notebook.id)
  const unpublish = useUnpublishFromGallery(notebook.id)
  const [title, setTitle] = useState('')
  const [summary, setSummary] = useState('')
  const [editing, setEditing] = useState(false)

  const entry = status?.entry ?? null
  const startEditing = () => {
    setTitle(entry?.title ?? notebook.name)
    setSummary(entry?.summary ?? notebook.description ?? '')
    setEditing(true)
  }
  const link = entry?.url_path ? `${window.location.origin}${entry.url_path}` : null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('collab.gallery.notebookDialogTitle')}</DialogTitle>
          <DialogDescription>{t('collab.gallery.notebookDialogDescription')}</DialogDescription>
        </DialogHeader>
        {status && !status.can_manage ? (
          <p className="text-sm text-muted-foreground">{t('collab.gallery.ownerOnly')}</p>
        ) : status ? (
          <div className="space-y-6">
            {multiUser && (
              <section className="space-y-2">
                <label className="flex items-start gap-2 text-sm">
                  <Checkbox
                    checked={status.featured}
                    disabled={setFeatured.isPending}
                    onCheckedChange={(value) => setFeatured.mutate(value === true)}
                    aria-label={t('collab.gallery.featureToggle')}
                  />
                  <span>
                    <span className="font-medium">{t('collab.gallery.featureToggle')}</span>
                    <span className="block text-xs text-muted-foreground">{t('collab.gallery.featureHelp')}</span>
                  </span>
                </label>
              </section>
            )}

            <section className="space-y-3 border-t pt-4">
              <div>
                <h3 className="text-sm font-medium">{t('collab.gallery.publishHeading')}</h3>
                <p className="text-xs text-muted-foreground">
                  {status.public_enabled ? t('collab.gallery.publishHelp') : t('collab.gallery.publishHelpOff')}
                </p>
              </div>
              {entry && !editing && (
                <div className="space-y-2 rounded-md border p-3 text-sm">
                  <div className="font-medium">{entry.title}</div>
                  {entry.summary && <p className="text-muted-foreground">{entry.summary}</p>}
                  {entry.hidden && <p className="text-xs text-warn">{t('collab.gallery.hiddenByAdmin')}</p>}
                  {link && (
                    <div className="flex gap-2">
                      <Input readOnly value={link} aria-label={t('collab.gallery.galleryLink')} className="h-8 text-xs" />
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={async () => {
                          await navigator.clipboard.writeText(link)
                          toast.success(t('collab.gallery.linkCopied'))
                        }}
                      >
                        {t('collab.gallery.copyLink')}
                      </Button>
                    </div>
                  )}
                </div>
              )}
              {editing ? (
                <form
                  className="space-y-3"
                  onSubmit={(event) => {
                    event.preventDefault()
                    publish.mutate(
                      { title: title.trim() || undefined, summary: summary.trim() },
                      { onSuccess: () => setEditing(false) }
                    )
                  }}
                >
                  <div className="space-y-1.5">
                    <Label htmlFor="gallery-entry-title">{t('collab.gallery.entryTitle')}</Label>
                    <Input
                      id="gallery-entry-title"
                      value={title}
                      maxLength={120}
                      onChange={(event) => setTitle(event.target.value)}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="gallery-entry-summary">{t('collab.gallery.entrySummary')}</Label>
                    <Textarea
                      id="gallery-entry-summary"
                      value={summary}
                      maxLength={1000}
                      rows={3}
                      onChange={(event) => setSummary(event.target.value)}
                    />
                  </div>
                  <p className="text-xs text-muted-foreground">{t('collab.gallery.publishWarning')}</p>
                  <div className="flex justify-end gap-2">
                    <Button type="button" variant="outline" size="sm" onClick={() => setEditing(false)}>
                      {t('common.cancel')}
                    </Button>
                    <Button type="submit" size="sm" disabled={publish.isPending}>
                      {entry ? t('common.save') : t('collab.gallery.publish')}
                    </Button>
                  </div>
                </form>
              ) : (
                <div className="flex gap-2">
                  <Button size="sm" variant={entry ? 'outline' : 'default'} onClick={startEditing}>
                    {entry ? t('collab.gallery.editEntry') : t('collab.gallery.publish')}
                  </Button>
                  {entry && (
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-destructive"
                      disabled={unpublish.isPending}
                      onClick={() => unpublish.mutate()}
                    >
                      {t('collab.gallery.unpublish')}
                    </Button>
                  )}
                </div>
              )}
            </section>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

/** The header buttons: "Duplicate" for anyone who may create, "Gallery" for owners. */
export function NotebookGalleryButton({ notebook }: { notebook: NotebookRef }) {
  const { t } = useTranslation()
  const { canWrite } = useAccountRole()
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [copyOpen, setCopyOpen] = useState(false)

  return (
    <>
      {canWrite && (
        <Button variant="outline" size="sm" onClick={() => setCopyOpen(true)}>
          <Copy className="mr-1 h-4 w-4" />
          {t('collab.gallery.duplicate')}
        </Button>
      )}
      {canWrite && (
        <Button variant="outline" size="sm" onClick={() => setGalleryOpen(true)}>
          <LayoutGrid className="mr-1 h-4 w-4" />
          {t('collab.gallery.navLabel')}
        </Button>
      )}
      <NotebookGalleryDialog notebook={notebook} open={galleryOpen} onOpenChange={setGalleryOpen} />
      <DuplicateNotebookDialog
        open={copyOpen}
        onOpenChange={setCopyOpen}
        notebookId={notebook.id}
        notebookName={notebook.name}
      />
    </>
  )
}
