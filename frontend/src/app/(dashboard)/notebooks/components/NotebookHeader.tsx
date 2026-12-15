'use client'

import { useState } from 'react'
import { NotebookResponse } from '@/lib/types/api'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Archive, ArchiveRestore, BarChart3, Copy, LayoutGrid, MoreHorizontal, Trash2 } from 'lucide-react'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useUpdateNotebook } from '@/lib/hooks/use-notebooks'
import { NotebookDeleteDialog } from './NotebookDeleteDialog'
import { useNotebookExtraActions } from '@/components/notebooks/NotebookExtraActions'
import { KnowledgeGraphButton } from '@/components/knowledge-graph/KnowledgeGraphDialog'
import { ItemTagChips } from '@/components/tags/TagChips'
import { formatDistanceToNow } from 'date-fns'
import { getDateLocale } from '@/lib/utils/date-locale'
import { InlineEdit } from '@/components/common/InlineEdit'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ShareButton } from '@/components/accounts/ShareDialog'
import { NotebookCommentsButton } from '@/components/comments/CommentsButton'
import { NotebookPresence } from '@/components/coediting/NotebookPresence'
import { NotebookGalleryDialog } from '@/components/gallery/NotebookGalleryDialog'
import { DuplicateNotebookDialog } from '@/components/gallery/DuplicateNotebookDialog'
import { NotebookUsageDialog, useCanSeeNotebookUsage } from '@/components/collab/analytics/NotebookUsageDialog'

interface NotebookHeaderProps {
  notebook: NotebookResponse
}

type HeaderDialog = 'duplicate' | 'gallery' | 'usage' | 'delete'

/**
 * The notebook's title and actions. Only the actions used most are buttons;
 * the rest are in the menu, so that the title always has room. Add a new
 * action to the menu, not to the row.
 */
export function NotebookHeader({ notebook }: NotebookHeaderProps) {
  const { t, language } = useTranslation()
  const dfLocale = getDateLocale(language)
  const { canWrite } = useAccountRole()
  const canSeeUsage = useCanSeeNotebookUsage(notebook.id)
  const extraActions = useNotebookExtraActions(notebook)
  // Outside the menu: its content unmounts when it closes.
  const [openDialog, setOpenDialog] = useState<HeaderDialog | null>(null)
  const dialogProps = (name: HeaderDialog) => ({
    open: openDialog === name,
    onOpenChange: (open: boolean) => setOpenDialog(open ? name : null),
  })

  const updateNotebook = useUpdateNotebook()

  const handleUpdateName = async (name: string) => {
    if (!name || name === notebook.name) return
    
    await updateNotebook.mutateAsync({
      id: notebook.id,
      data: { name }
    })
  }

  const handleUpdateDescription = async (description: string) => {
    if (description === notebook.description) return
    
    await updateNotebook.mutateAsync({
      id: notebook.id,
      data: { description }
    })
  }

  const handleArchiveToggle = () => {
    updateNotebook.mutate({
      id: notebook.id,
      data: { archived: !notebook.archived }
    })
  }

  return (
    <>
      <div className="border-b pb-6">
        <div className="space-y-2">
          <div className="flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
            <h1 className="flex items-center gap-3 flex-1 min-w-0">
              <InlineEdit
                id="notebook-name"
                name="notebook-name"
                value={notebook.name}
                onSave={handleUpdateName}
                className="font-display text-2xl font-bold tracking-tight line-clamp-2 break-words text-left"
                inputClassName="font-display text-2xl font-bold tracking-tight"
                placeholder={t('notebooks.namePlaceholder')}
                title={notebook.name}
              />
              {notebook.archived && (
                <Badge variant="secondary">{t('notebooks.archived')}</Badge>
              )}
            </h1>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <NotebookPresence notebookId={notebook.id} />
              <KnowledgeGraphButton notebookId={notebook.id} />
              <NotebookCommentsButton notebookId={notebook.id} />
              <ShareButton notebookId={notebook.id} />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="sm" aria-label={t('common.actions')} title={t('common.actions')}>
                    <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {canWrite && (
                    <DropdownMenuItem onClick={() => setOpenDialog('duplicate')}>
                      <Copy className="h-4 w-4 mr-2" />
                      {t('collab.gallery.duplicate')}
                    </DropdownMenuItem>
                  )}
                  {canWrite && (
                    <DropdownMenuItem onClick={() => setOpenDialog('gallery')}>
                      <LayoutGrid className="h-4 w-4 mr-2" />
                      {t('collab.gallery.navLabel')}
                    </DropdownMenuItem>
                  )}
                  {canSeeUsage && (
                    <DropdownMenuItem onClick={() => setOpenDialog('usage')}>
                      <BarChart3 className="h-4 w-4 mr-2" />
                      {t('collab.analytics.usageButton')}
                    </DropdownMenuItem>
                  )}
                  {(canWrite || canSeeUsage) && <DropdownMenuSeparator />}
                  {extraActions.menuItems}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={handleArchiveToggle}>
                    {notebook.archived ? (
                      <ArchiveRestore className="h-4 w-4 mr-2" />
                    ) : (
                      <Archive className="h-4 w-4 mr-2" />
                    )}
                    {notebook.archived ? t('notebooks.unarchive') : t('notebooks.archive')}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={() => setOpenDialog('delete')}
                    className="text-destructive focus:text-destructive"
                  >
                    <Trash2 className="h-4 w-4 mr-2" />
                    {t('common.delete')}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>

          {/* Signature: one short flat fern underline — one hue, no show */}
          <div aria-hidden className="h-[3px] w-14 rounded-[1px] bg-fern" />

          <ItemTagChips itemId={notebook.id} type="notebook" />

          <InlineEdit
            id="notebook-description"
            name="notebook-description"
            value={notebook.description || ''}
            onSave={handleUpdateDescription}
            className="text-muted-foreground"
            inputClassName="text-muted-foreground"
            placeholder={t('notebooks.addDescription')}
            multiline
            emptyText={t('notebooks.addDescription')}
          />
          
          <div className="text-xs text-muted-foreground">
            {t('common.created', { time: formatDistanceToNow(new Date(notebook.created), { addSuffix: true, locale: dfLocale }) })} • 
            {t('common.updated', { time: formatDistanceToNow(new Date(notebook.updated), { addSuffix: true, locale: dfLocale }) })}
          </div>
        </div>
      </div>

      <NotebookDeleteDialog
        {...dialogProps('delete')}
        notebookId={notebook.id}
        notebookName={notebook.name}
        redirectAfterDelete
      />
      <NotebookGalleryDialog notebook={notebook} {...dialogProps('gallery')} />
      <DuplicateNotebookDialog
        notebookId={notebook.id}
        notebookName={notebook.name}
        {...dialogProps('duplicate')}
      />
      <NotebookUsageDialog notebookId={notebook.id} {...dialogProps('usage')} />
      {extraActions.dialogs}
    </>
  )
}
