// Nested folders (collections with a parent, ADR-044): building the tree,
// checking a drop before sending it, and the drag-and-drop payloads.
import type { Folder } from '@/lib/types/gallery'

export interface FolderNode {
  folder: Folder
  children: FolderNode[]
  depth: number
}

/** Folders as a tree, siblings by position then name. Orphans go to the top. */
export function buildFolderTree(folders: Folder[]): FolderNode[] {
  const ids = new Set(folders.map((f) => f.id))
  const byParent = new Map<string | null, Folder[]>()
  for (const folder of folders) {
    const parent = folder.parent_id && ids.has(folder.parent_id) ? folder.parent_id : null
    byParent.set(parent, [...(byParent.get(parent) ?? []), folder])
  }
  const order = (a: Folder, b: Folder) =>
    (a.position ?? 0) - (b.position ?? 0) || a.name.localeCompare(b.name)
  const seen = new Set<string>()
  const build = (parent: string | null, depth: number): FolderNode[] =>
    (byParent.get(parent) ?? [])
      .slice()
      .sort(order)
      .filter((folder) => !seen.has(folder.id) && seen.add(folder.id))
      .map((folder) => ({ folder, depth, children: build(folder.id, depth + 1) }))
  return build(null, 0)
}

/** ``folderId`` and every folder above it, nearest first. */
export function ancestorsOf(folders: Folder[], folderId: string | null): string[] {
  const parents = new Map(folders.map((f) => [f.id, f.parent_id ?? null]))
  const chain: string[] = []
  let current = folderId
  while (current && !chain.includes(current)) {
    chain.push(current)
    current = parents.get(current) ?? null
  }
  return chain
}

/** Whether a folder may be dropped into ``target`` (null: the top level). */
export function canMoveFolder(folders: Folder[], folderId: string, target: string | null): boolean {
  if (target === null) {
    return folders.find((f) => f.id === folderId)?.parent_id != null
  }
  if (target === folderId) return false
  const folder = folders.find((f) => f.id === folderId)
  if ((folder?.parent_id ?? null) === target) return false
  return !ancestorsOf(folders, target).includes(folderId)
}

/** Every notebook in a folder and its subfolders. */
export function notebooksUnder(folders: Folder[], folderId: string): Set<string> {
  const result = new Set<string>()
  for (const folder of folders) {
    if (ancestorsOf(folders, folder.id).includes(folderId)) {
      folder.notebook_ids.forEach((id) => result.add(id))
    }
  }
  return result
}

export const DRAG_NOTEBOOK = 'application/x-open-notebook-notebook'
export const DRAG_FOLDER = 'application/x-open-notebook-folder'

export interface DraggedNotebook {
  notebookId: string
  fromFolderId: string | null
}

export function setDraggedNotebook(
  data: DataTransfer,
  notebookId: string,
  fromFolderId: string | null = null
): void {
  data.setData(DRAG_NOTEBOOK, JSON.stringify({ notebookId, fromFolderId }))
  data.effectAllowed = 'move'
}

export function setDraggedFolder(data: DataTransfer, folderId: string): void {
  data.setData(DRAG_FOLDER, folderId)
  data.effectAllowed = 'move'
}

export function readDrop(
  data: DataTransfer
): { kind: 'notebook'; value: DraggedNotebook } | { kind: 'folder'; value: string } | null {
  const folder = data.getData(DRAG_FOLDER)
  if (folder) return { kind: 'folder', value: folder }
  const raw = data.getData(DRAG_NOTEBOOK)
  if (!raw) return null
  try {
    const value = JSON.parse(raw) as DraggedNotebook
    return typeof value?.notebookId === 'string' ? { kind: 'notebook', value } : null
  } catch {
    return null
  }
}

/** Whether a drag carries something a folder accepts (types only: data is hidden until drop). */
export function isFolderDrag(data: DataTransfer): boolean {
  const types = Array.from(data.types ?? [])
  return types.includes(DRAG_FOLDER) || types.includes(DRAG_NOTEBOOK)
}
