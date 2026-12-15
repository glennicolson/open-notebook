'use client'

import { Suspense, useEffect } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { ChevronRight, Folder as FolderIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ancestorsOf, setDraggedFolder } from '@/lib/utils/folder-tree'
import { folderHref } from './SidebarFolders'
import { useFolderDrop } from './use-folder-drop'

/** The folder in the URL (``/notebooks?folder=<id>``), read where it changes. */
function FolderParam({ onChange }: { onChange: (folderId: string | null) => void }) {
  const params = useSearchParams()
  const folder = params?.get('folder') ?? null
  useEffect(() => {
    onChange(folder)
  }, [folder, onChange])
  return null
}

/** Follows ``?folder=``; useSearchParams needs its own Suspense boundary. */
export function FolderParamSync({ onChange }: { onChange: (folderId: string | null) => void }) {
  return (
    <Suspense fallback={null}>
      <FolderParam onChange={onChange} />
    </Suspense>
  )
}

/** The folder being read now, as of a drag: lets a card drag say where it came from. */
export function currentFolderFromUrl(): string | null {
  if (typeof window === 'undefined') return null
  return new URLSearchParams(window.location.search).get('folder')
}

/**
 * Notebooks › Research › Physics, with the subfolders below. Every crumb and
 * subfolder takes drops: a notebook or folder dragged onto one moves there.
 */
export function FolderBreadcrumb({ folderId }: { folderId: string }) {
  const { t } = useTranslation()
  const { canWrite } = useAccountRole()
  const { folders, dropTargetProps, overTarget } = useFolderDrop()
  const chain = ancestorsOf(folders, folderId)
    .reverse()
    .map((id) => folders.find((f) => f.id === id))
    .filter((f): f is NonNullable<typeof f> => !!f)
  const children = folders
    .filter((f) => f.parent_id === folderId)
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.name.localeCompare(b.name))
  if (chain.length === 0) return null

  const drop = (target: string | null) => (canWrite ? dropTargetProps(target) : {})
  const highlight = (target: string | null) =>
    overTarget === target ? 'ring-1 ring-fern bg-fern-tint' : undefined

  return (
    <div className="space-y-2">
      <nav aria-label={t('collab.gallery.breadcrumb')}>
        <ol className="flex flex-wrap items-center gap-1 text-sm">
          <li {...drop(null)} className={cn('rounded px-1', highlight(null))}>
            <Link href="/notebooks" className="text-muted-foreground hover:text-foreground">
              {t('navigation.notebooks')}
            </Link>
          </li>
          {chain.map((folder, index) => (
            <li key={folder.id} className="flex items-center gap-1">
              <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
              <span {...drop(folder.id)} className={cn('rounded px-1', highlight(folder.id))}>
                {index === chain.length - 1 ? (
                  <span aria-current="page" className="font-medium">
                    {folder.name}
                  </span>
                ) : (
                  <Link href={folderHref(folder.id)} className="text-muted-foreground hover:text-foreground">
                    {folder.name}
                  </Link>
                )}
              </span>
            </li>
          ))}
        </ol>
      </nav>
      {children.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={t('collab.gallery.subfolders')}>
          {children.map((child) => (
            <li key={child.id}>
              <Link
                href={folderHref(child.id)}
                draggable={canWrite}
                onDragStart={(event) => setDraggedFolder(event.dataTransfer, child.id)}
                {...drop(child.id)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-sm hover:bg-muted',
                  highlight(child.id)
                )}
              >
                <FolderIcon className="h-3.5 w-3.5" aria-hidden />
                {child.name}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
