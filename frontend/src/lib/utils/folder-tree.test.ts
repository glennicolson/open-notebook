import { describe, expect, it } from 'vitest'
import type { Folder } from '@/lib/types/gallery'
import {
  DRAG_FOLDER,
  DRAG_NOTEBOOK,
  ancestorsOf,
  buildFolderTree,
  canMoveFolder,
  isFolderDrag,
  notebooksUnder,
  readDrop,
  setDraggedFolder,
  setDraggedNotebook,
} from './folder-tree'

function folder(id: string, parent: string | null, extra: Partial<Folder> = {}): Folder {
  return {
    id,
    name: id.replace('collection:', ''),
    description: '',
    notebook_ids: [],
    parent_id: parent,
    position: 0,
    ...extra,
  } as Folder
}

const folders = [
  folder('collection:b', null),
  folder('collection:a', null),
  folder('collection:a1', 'collection:a', { notebook_ids: ['notebook:1'] }),
  folder('collection:a1x', 'collection:a1', { notebook_ids: ['notebook:2'] }),
  folder('collection:orphan', 'collection:gone'),
]

/** A DataTransfer stand-in: jsdom has none. */
function transfer(): DataTransfer {
  const data = new Map<string, string>()
  return {
    setData: (type: string, value: string) => data.set(type, value),
    getData: (type: string) => data.get(type) ?? '',
    get types() {
      return Array.from(data.keys())
    },
    effectAllowed: 'none',
    dropEffect: 'none',
  } as unknown as DataTransfer
}

describe('folder tree', () => {
  it('nests folders by parent, sorted, with orphans at the top level', () => {
    const tree = buildFolderTree(folders)
    expect(tree.map((n) => n.folder.id)).toEqual(['collection:a', 'collection:b', 'collection:orphan'])
    expect(tree[0].children[0].folder.id).toBe('collection:a1')
    expect(tree[0].children[0].children[0].depth).toBe(2)
  })

  it('survives a cycle in the data without looping', () => {
    const looped = [folder('collection:x', 'collection:y'), folder('collection:y', 'collection:x')]
    expect(() => buildFolderTree(looped)).not.toThrow()
    expect(ancestorsOf(looped, 'collection:x')).toEqual(['collection:x', 'collection:y'])
  })

  it('refuses to drop a folder into itself or below itself', () => {
    expect(canMoveFolder(folders, 'collection:a', 'collection:a')).toBe(false)
    expect(canMoveFolder(folders, 'collection:a', 'collection:a1x')).toBe(false)
    expect(canMoveFolder(folders, 'collection:a1x', 'collection:b')).toBe(true)
    // Already there: nothing to do.
    expect(canMoveFolder(folders, 'collection:a1', 'collection:a')).toBe(false)
    expect(canMoveFolder(folders, 'collection:a', null)).toBe(false)
    expect(canMoveFolder(folders, 'collection:a1', null)).toBe(true)
  })

  it('lists notebooks in a folder and its subfolders', () => {
    expect(notebooksUnder(folders, 'collection:a')).toEqual(new Set(['notebook:1', 'notebook:2']))
  })

  it('round-trips drag payloads', () => {
    const notebookDrag = transfer()
    setDraggedNotebook(notebookDrag, 'notebook:1', 'collection:a1')
    expect(isFolderDrag(notebookDrag)).toBe(true)
    expect(readDrop(notebookDrag)).toEqual({
      kind: 'notebook',
      value: { notebookId: 'notebook:1', fromFolderId: 'collection:a1' },
    })

    const folderDrag = transfer()
    setDraggedFolder(folderDrag, 'collection:b')
    expect(readDrop(folderDrag)).toEqual({ kind: 'folder', value: 'collection:b' })

    const junk = transfer()
    junk.setData(DRAG_NOTEBOOK, '{not json')
    expect(readDrop(junk)).toBeNull()
    const other = transfer()
    other.setData('text/plain', 'hello')
    expect(isFolderDrag(other)).toBe(false)
    expect(DRAG_FOLDER).not.toBe(DRAG_NOTEBOOK)
  })
})
