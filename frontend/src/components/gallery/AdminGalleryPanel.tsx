'use client'

import { useState } from 'react'
import { ArrowDown, ArrowUp, Eye, EyeOff, ExternalLink, Pin, PinOff, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import {
  useAdminGallery,
  useCurateEntry,
  useRemoveGalleryEntry,
  useUpdateGallerySettings,
} from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { GalleryEntry } from '@/lib/types/gallery'

/** Admins: the public page on or off, and what is on it (pin, hide, order, remove). */
export function AdminGalleryPanel() {
  const { t } = useTranslation()
  const { data } = useAdminGallery(true)
  const updateSettings = useUpdateGallerySettings()
  const curate = useCurateEntry()
  const remove = useRemoveGalleryEntry()
  // null until edited: the field shows the saved title.
  const [title, setTitle] = useState<string | null>(null)

  if (!data) return null
  const entries = data.entries

  const move = (entry: GalleryEntry, delta: number) => {
    const ordered = [...entries]
    const index = ordered.findIndex((e) => e.id === entry.id)
    if (!ordered[index + delta]) return
    ordered.splice(index, 1)
    ordered.splice(index + delta, 0, entry)
    // Number the whole list so the new order holds; send only what changed.
    ordered.forEach((item, position) => {
      if (item.position !== position) curate.mutate({ id: item.id, data: { position } })
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('collab.gallery.adminTitle')}</CardTitle>
        <CardDescription>{t('collab.gallery.adminDescription')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={data.settings.public_enabled}
            onCheckedChange={(value) => updateSettings.mutate({ public_enabled: value === true })}
            aria-label={t('collab.gallery.publicToggle')}
          />
          <span>
            <span className="font-medium">{t('collab.gallery.publicToggle')}</span>
            <span className="block text-xs text-muted-foreground">{t('collab.gallery.publicToggleHelp')}</span>
          </span>
        </label>
        {data.settings.public_enabled && (
          <a href="/public-gallery" target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm underline underline-offset-2">
            <ExternalLink className="h-3.5 w-3.5" />
            {t('collab.gallery.openPublicPage')}
          </a>
        )}
        <form
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            updateSettings.mutate({ title: (title ?? data.settings.title).trim() })
          }}
        >
          <div className="flex-1 space-y-1.5">
            <Label htmlFor="gallery-title">{t('collab.gallery.publicTitle')}</Label>
            <Input
              id="gallery-title"
              value={title ?? data.settings.title}
              maxLength={80}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={t('collab.gallery.publicDefaultTitle')}
            />
          </div>
          <Button type="submit" variant="outline" size="sm" disabled={updateSettings.isPending}>
            {t('common.save')}
          </Button>
        </form>

        {entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('collab.gallery.noEntries')}</p>
        ) : (
          <ul className="divide-y rounded-md border">
            {entries.map((entry, index) => (
              <li key={entry.id} className="flex flex-wrap items-center gap-2 p-2 text-sm">
                <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate font-medium">{entry.title}</span>
                    {entry.pinned && <Badge variant="secondary">{t('collab.gallery.pinned')}</Badge>}
                    {entry.hidden && <Badge variant="outline">{t('collab.gallery.hidden')}</Badge>}
                    {!entry.link_alive && (
                      <Badge variant="outline" className="text-destructive">
                        {t('collab.gallery.linkGone')}
                      </Badge>
                    )}
                  </div>
                  <span className="text-xs text-muted-foreground">
                    {t('collab.gallery.publishedBy', { name: entry.published_by || '—', notebook: entry.notebook_name })}
                  </span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={t('collab.gallery.moveUp')}
                  disabled={index === 0}
                  onClick={() => move(entry, -1)}
                >
                  <ArrowUp className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={t('collab.gallery.moveDown')}
                  disabled={index === entries.length - 1}
                  onClick={() => move(entry, 1)}
                >
                  <ArrowDown className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={t(entry.pinned ? 'collab.gallery.unpin' : 'collab.gallery.pin')}
                  onClick={() => curate.mutate({ id: entry.id, data: { pinned: !entry.pinned } })}
                >
                  {entry.pinned ? <PinOff className="h-4 w-4" /> : <Pin className="h-4 w-4" />}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={t(entry.hidden ? 'collab.gallery.show' : 'collab.gallery.hide')}
                  onClick={() => curate.mutate({ id: entry.id, data: { hidden: !entry.hidden } })}
                >
                  {entry.hidden ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-destructive"
                  aria-label={t('collab.gallery.removeEntry')}
                  onClick={() => {
                    if (window.confirm(t('collab.gallery.removeEntryConfirm', { title: entry.title }))) {
                      remove.mutate(entry.id)
                    }
                  }}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
