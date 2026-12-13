'use client'

import { useState } from 'react'
import { Tags } from 'lucide-react'
import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import { TagEditorDialog } from '@/components/tags/TagEditor'
import { useTranslation } from '@/lib/hooks/use-translation'
import { TaggableType } from '@/lib/types/organization'

/**
 * The "Edit tags" action for one item: a ready-made menu item and the dialog
 * it opens. Render `dialog` outside the menu, whose content unmounts on close.
 */
export function useTagEditorDialog(itemId: string, itemType: TaggableType, itemName: string) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)

  const menuItem = (
    <DropdownMenuItem
      onClick={(event) => {
        event.stopPropagation()
        setOpen(true)
      }}
    >
      <Tags className="h-4 w-4 mr-2" />
      {t('organization.editTags')}
    </DropdownMenuItem>
  )

  const dialog = (
    <TagEditorDialog
      open={open}
      onOpenChange={setOpen}
      itemId={itemId}
      itemType={itemType}
      itemName={itemName}
    />
  )

  return { open: () => setOpen(true), menuItem, dialog }
}
