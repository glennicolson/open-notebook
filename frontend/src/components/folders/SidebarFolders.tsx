'use client'

import { useState } from 'react'
import Link from 'next/link'
import { ChevronDown, ChevronRight, Folder as FolderIcon, FolderPlus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useCreateFolder } from '@/lib/hooks/use-gallery'
import { useTranslation } from '@/lib/hooks/use-translation'
import { buildFolderTree, setDraggedFolder, type FolderNode } from '@/lib/utils/folder-tree'
import { useFolderDrop } from './use-folder-drop'

export function folderHref(folderId: string): string {
  return `/notebooks?folder=${encodeURIComponent(folderId)}`
}

function FolderRow({
  node,
  expanded,
  toggle,
  drop,
  overTarget,
  canEdit,
}: {
  node: FolderNode
  expanded: Set<string>
  toggle: (id: string) => void
  drop: ReturnType<typeof useFolderDrop>['dropTargetProps']
  overTarget: string | null | undefined
  canEdit: boolean
}) {
  const { t } = useTranslation()
  const { folder, children } = node
  const open = expanded.has(folder.id)
  return (
    <li>
      <div
        {...(canEdit ? drop(folder.id) : {})}
        draggable={canEdit}
        onDragStart={(event) => setDraggedFolder(event.dataTransfer, folder.id)}
        data-testid={`folder-${folder.id}`}
        className={cn(
          'flex items-center gap-1 rounded-md pr-2 text-[13px] text-sidebar-foreground/80 hover:bg-popover',
          overTarget === folder.id && 'ring-1 ring-inset ring-fern bg-popover'
        )}
        style={{ paddingLeft: `${node.depth * 12 + 4}px` }}
      >
        {children.length > 0 ? (
          <button
            type="button"
            onClick={() => toggle(folder.id)}
            className="rounded p-0.5"
            aria-label={t(open ? 'collab.gallery.collapseFolder' : 'collab.gallery.expandFolder', {
              name: folder.name,
            })}
            aria-expanded={open}
          >
            {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          </button>
        ) : (
          <span className="w-4 shrink-0" aria-hidden />
        )}
        <Link href={folderHref(folder.id)} className="flex min-w-0 flex-1 items-center gap-2 py-1">
          <FolderIcon className="h-3.5 w-3.5 shrink-0 opacity-70" aria-hidden />
          <span className="truncate">{folder.name}</span>
          <span className="ml-auto text-[10px] text-sidebar-foreground/70">
            {folder.notebook_ids.length || ''}
          </span>
        </Link>
      </div>
      {open && children.length > 0 && (
        <ul>
          {children.map((child) => (
            <FolderRow
              key={child.folder.id}
              node={child}
              expanded={expanded}
              toggle={toggle}
              drop={drop}
              overTarget={overTarget}
              canEdit={canEdit}
            />
          ))}
        </ul>
      )}
    </li>
  )
}

/**
 * The folder tree in the sidebar. Drag a folder onto another to nest it (or
 * onto "Folders" to bring it to the top level); drag a notebook card onto a
 * folder to move it there.
 */
export function SidebarFolders({ collapsed }: { collapsed: boolean }) {
  const { t } = useTranslation()
  const { canWrite } = useAccountRole()
  const { folders, dropTargetProps, overTarget } = useFolderDrop()
  const createFolder = useCreateFolder()
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState('')

  if (collapsed) return null
  const tree = buildFolderTree(folders)
  const toggle = (id: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const submit = () => {
    const trimmed = name.trim()
    if (!trimmed) {
      setAdding(false)
      return
    }
    createFolder.mutate(
      { name: trimmed, parentId: null },
      {
        onSuccess: () => {
          setName('')
          setAdding(false)
        },
      }
    )
  }

  return (
    <div className="mt-3 space-y-1" aria-label={t('collab.gallery.folders')} role="group">
      <div
        {...(canWrite ? dropTargetProps(null) : {})}
        className={cn(
          'flex items-center justify-between rounded-md px-3',
          overTarget === null && 'ring-1 ring-inset ring-fern'
        )}
      >
        <h3 className="mb-1.5 text-[10.5px] font-bold uppercase tracking-[0.14em] text-sidebar-foreground/70">
          {t('collab.gallery.folders')}
        </h3>
        {canWrite && (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 w-6 p-0"
            onClick={() => setAdding(true)}
            aria-label={t('collab.gallery.newFolder')}
            title={t('collab.gallery.newFolder')}
          >
            <FolderPlus className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>
      {adding && (
        <form
          className="px-2"
          onSubmit={(event) => {
            event.preventDefault()
            submit()
          }}
        >
          <Input
            autoFocus
            value={name}
            onChange={(event) => setName(event.target.value)}
            onBlur={submit}
            placeholder={t('collab.gallery.folderName')}
            aria-label={t('collab.gallery.folderName')}
            className="h-7 text-xs"
          />
        </form>
      )}
      {tree.length === 0 && !adding ? (
        <p className="px-3 text-[11px] text-sidebar-foreground/70">{t('collab.gallery.noFolders')}</p>
      ) : (
        <ul>
          {tree.map((node) => (
            <FolderRow
              key={node.folder.id}
              node={node}
              expanded={expanded}
              toggle={toggle}
              drop={dropTargetProps}
              overTarget={overTarget}
              canEdit={canWrite}
            />
          ))}
        </ul>
      )}
      {tree.length > 0 && canWrite && (
        <p className="px-3 text-[10px] text-sidebar-foreground/70">{t('collab.gallery.dragHint')}</p>
      )}
    </div>
  )
}
