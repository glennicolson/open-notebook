import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { foldersApi } from '@/lib/api/gallery'
import { collectionsApi } from '@/lib/api/organization'
import { DRAG_FOLDER, DRAG_NOTEBOOK } from '@/lib/utils/folder-tree'
import { toast } from 'sonner'
import { SidebarFolders } from './SidebarFolders'
import { FolderBreadcrumb } from './FolderBreadcrumb'

vi.mock('@/lib/api/gallery', () => ({
  galleryApi: {},
  foldersApi: {
    move: vi.fn(),
    path: vi.fn(),
    moveNotebook: vi.fn(),
    removeNotebook: vi.fn(),
    create: vi.fn(),
  },
}))

vi.mock('@/lib/api/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api/organization')>()),
  collectionsApi: { list: vi.fn() },
}))

const role = { multiUser: true, isAdmin: false, canWrite: true, canManageInstance: false, role: 'editor' }
vi.mock('@/lib/hooks/use-accounts', () => ({ useAccountRole: () => role }))

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

const folders = [
  { id: 'collection:research', name: 'Research', description: '', notebook_ids: ['notebook:1'], parent_id: null, position: 0 },
  { id: 'collection:physics', name: 'Physics', description: '', notebook_ids: [], parent_id: 'collection:research', position: 0 },
  { id: 'collection:archive', name: 'Archive', description: '', notebook_ids: [], parent_id: null, position: 1 },
]

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

/** A drop event carrying drag data (jsdom has no DataTransfer). */
function dropOn(element: Element, data: Record<string, string>) {
  const dataTransfer = {
    types: Object.keys(data),
    getData: (type: string) => data[type] ?? '',
    dropEffect: 'none',
  }
  fireEvent.dragOver(element, { dataTransfer })
  fireEvent.drop(element, { dataTransfer })
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(collectionsApi.list).mockResolvedValue(folders as never)
})

describe('SidebarFolders', () => {
  it('shows the tree and expands subfolders', async () => {
    wrap(<SidebarFolders collapsed={false} />)
    expect(await screen.findByText('Research')).toBeInTheDocument()
    expect(screen.queryByText('Physics')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.expandFolder' }))
    expect(screen.getByText('Physics')).toBeInTheDocument()
    expect(screen.getByText('Research').closest('a')).toHaveAttribute(
      'href',
      '/notebooks?folder=collection%3Aresearch'
    )
  })

  it('moves a dropped notebook into the folder, out of the one it came from', async () => {
    vi.mocked(foldersApi.moveNotebook).mockResolvedValue(folders[2] as never)
    wrap(<SidebarFolders collapsed={false} />)
    const archive = (await screen.findByText('Archive')).closest('[data-testid]') as Element
    dropOn(archive, {
      [DRAG_NOTEBOOK]: JSON.stringify({ notebookId: 'notebook:1', fromFolderId: 'collection:research' }),
    })
    await waitFor(() =>
      expect(foldersApi.moveNotebook).toHaveBeenCalledWith(
        'collection:archive',
        'notebook:1',
        'collection:research'
      )
    )
  })

  it('nests a dropped folder, and refuses a drop into its own subfolder', async () => {
    vi.mocked(foldersApi.move).mockResolvedValue(folders[0] as never)
    wrap(<SidebarFolders collapsed={false} />)
    const archive = (await screen.findByText('Archive')).closest('[data-testid]') as Element
    dropOn(archive, { [DRAG_FOLDER]: 'collection:research' })
    await waitFor(() =>
      expect(foldersApi.move).toHaveBeenCalledWith('collection:research', 'collection:archive')
    )

    vi.mocked(foldersApi.move).mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.expandFolder' }))
    const physics = screen.getByText('Physics').closest('[data-testid]') as Element
    dropOn(physics, { [DRAG_FOLDER]: 'collection:research' })
    expect(toast.error).toHaveBeenCalledWith('collab.gallery.folderCycle')
    expect(foldersApi.move).not.toHaveBeenCalled()
  })

  it('creates a top-level folder', async () => {
    vi.mocked(foldersApi.create).mockResolvedValue(folders[0] as never)
    wrap(<SidebarFolders collapsed={false} />)
    fireEvent.click(await screen.findByRole('button', { name: 'collab.gallery.newFolder' }))
    const input = screen.getByLabelText('collab.gallery.folderName')
    fireEvent.change(input, { target: { value: 'Ideas' } })
    fireEvent.submit(input.closest('form') as HTMLFormElement)
    await waitFor(() => expect(foldersApi.create).toHaveBeenCalledWith('Ideas', null))
  })

  it('renders nothing when the sidebar is collapsed', () => {
    const { container } = wrap(<SidebarFolders collapsed />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('FolderBreadcrumb', () => {
  it('shows the path and subfolders, and takes drops on the crumbs', async () => {
    vi.mocked(foldersApi.move).mockResolvedValue(folders[1] as never)
    wrap(<FolderBreadcrumb folderId="collection:research" />)
    expect(await screen.findByText('Research')).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'navigation.notebooks' })).toHaveAttribute('href', '/notebooks')
    expect(screen.getByRole('link', { name: 'Physics' })).toBeInTheDocument()

    // Dropping a subfolder on "Notebooks" brings it to the top level.
    dropOn(screen.getByRole('link', { name: 'navigation.notebooks' }).closest('li') as Element, {
      [DRAG_FOLDER]: 'collection:physics',
    })
    await waitFor(() =>
      expect(foldersApi.move).toHaveBeenCalledWith('collection:physics', null)
    )
  })
})
