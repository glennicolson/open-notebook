'use client'

import { useState } from 'react'
import { Download, Merge, MoreHorizontal, Tags } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { TagEditorDialog } from '@/components/tags/TagEditor'
import { MergeNotebookDialog } from '@/components/notebooks/MergeNotebookDialog'
import { useExportNotebook } from '@/lib/hooks/use-portability'
import { useTranslation } from '@/lib/hooks/use-translation'

interface NotebookRef {
  id: string
  name: string
}

/**
 * Tags, export and merge for one notebook: the items for its actions menu and
 * the dialogs they open. The dialogs are returned separately because a menu's
 * content unmounts when it closes — render them outside the menu.
 */
export function useNotebookExtraActions(notebook: NotebookRef) {
  const { t } = useTranslation()
  const [tagsOpen, setTagsOpen] = useState(false)
  const [mergeOpen, setMergeOpen] = useState(false)
  const exportNotebook = useExportNotebook()

  const menuItems = (
    <>
      <DropdownMenuItem
        onClick={(event) => {
          event.stopPropagation()
          setTagsOpen(true)
        }}
      >
        <Tags className="h-4 w-4 mr-2" />
        {t('organization.editTags')}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={(event) => {
          event.stopPropagation()
          exportNotebook.mutate({ id: notebook.id, name: notebook.name })
        }}
        disabled={exportNotebook.isPending}
      >
        <Download className="h-4 w-4 mr-2" />
        {t('portability.exportNotebook')}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={(event) => {
          event.stopPropagation()
          setMergeOpen(true)
        }}
      >
        <Merge className="h-4 w-4 mr-2" />
        {t('organization.mergeInto')}
      </DropdownMenuItem>
    </>
  )

  const dialogs = (
    <>
      <TagEditorDialog
        open={tagsOpen}
        onOpenChange={setTagsOpen}
        itemId={notebook.id}
        itemType="notebook"
        itemName={notebook.name}
      />
      <MergeNotebookDialog
        open={mergeOpen}
        onOpenChange={setMergeOpen}
        targetId={notebook.id}
        targetName={notebook.name}
      />
    </>
  )

  return { menuItems, dialogs }
}

/** The same actions behind their own "more" button, for places without a menu. */
export function NotebookExtraActionsMenu({ notebook }: { notebook: NotebookRef }) {
  const { t } = useTranslation()
  const { menuItems, dialogs } = useNotebookExtraActions(notebook)

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" aria-label={t('common.actions')}>
            <MoreHorizontal className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">{menuItems}</DropdownMenuContent>
      </DropdownMenu>
      {dialogs}
    </>
  )
}
