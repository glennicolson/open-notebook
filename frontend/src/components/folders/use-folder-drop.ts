'use client'

import { useState } from 'react'
import type { DragEvent } from 'react'
import { toast } from 'sonner'
import { useCollections } from '@/lib/hooks/use-collections'
import { useMoveFolder, useMoveNotebookToFolder } from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Folder } from '@/lib/types/gallery'
import { canMoveFolder, isFolderDrag, readDrop } from '@/lib/utils/folder-tree'

/**
 * Drop handling shared by the sidebar folders and the breadcrumb: a folder
 * dropped on a folder goes inside it (or to the top level for ``null``); a
 * notebook dropped on a folder moves there, out of the folder it came from.
 */
export function useFolderDrop() {
  const { t } = useTranslation()
  const { data } = useCollections()
  const folders = (data ?? []) as Folder[]
  const moveFolder = useMoveFolder()
  const moveNotebook = useMoveNotebookToFolder()
  const [over, setOver] = useState<string | null | undefined>(undefined)

  const dropTargetProps = (target: string | null) => ({
    onDragOver: (event: DragEvent) => {
      if (!isFolderDrag(event.dataTransfer)) return
      event.preventDefault()
      event.dataTransfer.dropEffect = 'move'
      setOver(target)
    },
    onDragLeave: () => setOver((current) => (current === target ? undefined : current)),
    onDrop: (event: DragEvent) => {
      event.preventDefault()
      setOver(undefined)
      const dropped = readDrop(event.dataTransfer)
      if (!dropped) return
      if (dropped.kind === 'folder') {
        const parent = folders.find((f) => f.id === dropped.value)?.parent_id ?? null
        // Dropped on itself or where it already is: nothing to do.
        if (dropped.value === target || parent === target) return
        if (!canMoveFolder(folders, dropped.value, target)) {
          toast.error(t('collab.gallery.folderCycle'))
          return
        }
        moveFolder.mutate({ id: dropped.value, parentId: target })
        return
      }
      if (target === null || dropped.value.fromFolderId === target) return
      moveNotebook.mutate({
        folderId: target,
        notebookId: dropped.value.notebookId,
        fromFolderId: dropped.value.fromFolderId,
      })
    },
  })

  return { folders, dropTargetProps, overTarget: over }
}
