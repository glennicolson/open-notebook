import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { galleryApi } from '@/lib/api/gallery'
import type {
  AdminGalleryResponse,
  GalleryEntry,
  GalleryResponse,
  NotebookGalleryStatus,
} from '@/lib/types/gallery'
import { GalleryView } from './GalleryView'
import { DuplicateNotebookDialog } from './DuplicateNotebookDialog'
import { NotebookGalleryDialog } from './NotebookGalleryDialog'
import { PublicGalleryPage } from './PublicGalleryPage'
import { AdminGalleryPanel } from './AdminGalleryPanel'

vi.mock('@/lib/api/gallery', () => ({
  galleryApi: {
    gallery: vi.fn(),
    status: vi.fn(),
    setFeatured: vi.fn(),
    publish: vi.fn(),
    unpublish: vi.fn(),
    duplicate: vi.fn(),
    admin: vi.fn(),
    updateSettings: vi.fn(),
    curate: vi.fn(),
    removeEntry: vi.fn(),
    publicGallery: vi.fn(),
  },
  foldersApi: {},
}))

const role = { multiUser: true, isAdmin: false, canWrite: true, canManageInstance: false, role: 'editor' }
vi.mock('@/lib/hooks/use-accounts', () => ({ useAccountRole: () => role }))

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

function entry(overrides: Partial<GalleryEntry> = {}): GalleryEntry {
  return {
    id: 'gallery_entry:1',
    notebook_id: 'notebook:1',
    notebook_name: 'Physics',
    title: 'Physics notes',
    summary: 'What we learned',
    pinned: false,
    hidden: false,
    position: 0,
    published_by: 'ed',
    published_at: null,
    link_alive: true,
    url_path: '/shared/onl_test',
    ...overrides,
  }
}

function gallery(overrides: Partial<GalleryResponse> = {}): GalleryResponse {
  return {
    featured: [
      {
        notebook_id: 'notebook:1',
        name: 'Physics',
        description: 'About physics',
        owner_name: 'ed',
        featured_at: null,
        source_count: 2,
        note_count: 3,
      },
    ],
    entries: [entry()],
    public_enabled: false,
    public_title: '',
    can_copy: true,
    is_admin: false,
    ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('GalleryView', () => {
  it('lists featured notebooks and copies one into your space without chats', async () => {
    vi.mocked(galleryApi.gallery).mockResolvedValue(gallery())
    vi.mocked(galleryApi.duplicate).mockResolvedValue({
      notebook_id: 'notebook:2',
      name: 'Physics (copy)',
      sources: 2,
      notes: 3,
      artifacts: 0,
      chat_sessions: 0,
      files: 1,
    })
    wrap(<GalleryView />)
    expect(await screen.findByText('Physics')).toBeInTheDocument()
    expect(screen.getByText('Physics notes')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /collab.gallery.copyToMine/ }))
    expect(await screen.findByText('collab.gallery.chatsStayPersonal')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.makeCopy' }))
    await waitFor(() =>
      expect(galleryApi.duplicate).toHaveBeenCalledWith('notebook:1', {
        name: undefined,
        include_chats: false,
      })
    )
  })

  it('explains why a viewer account cannot copy', async () => {
    vi.mocked(galleryApi.gallery).mockResolvedValue(gallery({ can_copy: false }))
    wrap(<GalleryView />)
    expect(await screen.findAllByText('collab.gallery.viewerCannotCopy')).not.toHaveLength(0)
    expect(screen.getByRole('button', { name: /collab.gallery.copyToMine/ })).toBeDisabled()
  })

  it('shows the curation panel only to admins', async () => {
    vi.mocked(galleryApi.gallery).mockResolvedValue(gallery({ is_admin: true }))
    vi.mocked(galleryApi.admin).mockResolvedValue({
      settings: { public_enabled: false, title: '' },
      entries: [entry()],
      featured: [],
    })
    wrap(<GalleryView />)
    expect(await screen.findByText('collab.gallery.adminTitle')).toBeInTheDocument()
  })
})

describe('AdminGalleryPanel', () => {
  const admin: AdminGalleryResponse = {
    settings: { public_enabled: false, title: '' },
    entries: [entry(), entry({ id: 'gallery_entry:2', title: 'Second', position: 1 })],
    featured: [],
  }

  it('turns the public page on, hides and reorders entries', async () => {
    vi.mocked(galleryApi.admin).mockResolvedValue(admin)
    vi.mocked(galleryApi.updateSettings).mockResolvedValue({ public_enabled: true, title: '' })
    vi.mocked(galleryApi.curate).mockResolvedValue(entry())
    wrap(<AdminGalleryPanel />)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'collab.gallery.publicToggle' }))
    await waitFor(() =>
      expect(galleryApi.updateSettings).toHaveBeenCalledWith({ public_enabled: true })
    )

    fireEvent.click(screen.getAllByRole('button', { name: 'collab.gallery.hide' })[0])
    await waitFor(() =>
      expect(galleryApi.curate).toHaveBeenCalledWith('gallery_entry:1', { hidden: true })
    )

    vi.mocked(galleryApi.curate).mockClear()
    fireEvent.click(screen.getAllByRole('button', { name: 'collab.gallery.moveDown' })[0])
    await waitFor(() => expect(galleryApi.curate).toHaveBeenCalledTimes(2))
    expect(galleryApi.curate).toHaveBeenCalledWith('gallery_entry:2', { position: 0 })
    expect(galleryApi.curate).toHaveBeenCalledWith('gallery_entry:1', { position: 1 })
  })
})

describe('NotebookGalleryDialog', () => {
  const notebook = { id: 'notebook:1', name: 'Physics', description: 'About physics' }
  const status = (overrides: Partial<NotebookGalleryStatus> = {}): NotebookGalleryStatus => ({
    notebook_id: 'notebook:1',
    featured: false,
    entry: null,
    can_manage: true,
    can_copy: true,
    public_enabled: false,
    ...overrides,
  })

  it('features and publishes for the owner', async () => {
    vi.mocked(galleryApi.status).mockResolvedValue(status())
    vi.mocked(galleryApi.setFeatured).mockResolvedValue(status({ featured: true }))
    vi.mocked(galleryApi.publish).mockResolvedValue(status({ entry: entry() }))
    wrap(<NotebookGalleryDialog notebook={notebook} open onOpenChange={() => {}} />)

    fireEvent.click(await screen.findByRole('checkbox', { name: 'collab.gallery.featureToggle' }))
    await waitFor(() => expect(galleryApi.setFeatured).toHaveBeenCalledWith('notebook:1', true))

    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.publish' }))
    expect(screen.getByText('collab.gallery.publishWarning')).toBeInTheDocument()
    expect(screen.getByLabelText('collab.gallery.entryTitle')).toHaveValue('Physics')
    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.publish' }))
    await waitFor(() =>
      expect(galleryApi.publish).toHaveBeenCalledWith('notebook:1', {
        title: 'Physics',
        summary: 'About physics',
      })
    )
  })

  it('unpublishes an entry', async () => {
    vi.mocked(galleryApi.status).mockResolvedValue(status({ entry: entry() }))
    vi.mocked(galleryApi.unpublish).mockResolvedValue(status())
    wrap(<NotebookGalleryDialog notebook={notebook} open onOpenChange={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: 'collab.gallery.unpublish' }))
    await waitFor(() => expect(galleryApi.unpublish).toHaveBeenCalledWith('notebook:1'))
  })

  it('tells non-owners only the owner can do this', async () => {
    vi.mocked(galleryApi.status).mockResolvedValue(status({ can_manage: false }))
    wrap(<NotebookGalleryDialog notebook={notebook} open onOpenChange={() => {}} />)
    expect(await screen.findByText('collab.gallery.ownerOnly')).toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })
})

describe('DuplicateNotebookDialog', () => {
  it('sends the name and the chats choice', async () => {
    vi.mocked(galleryApi.duplicate).mockResolvedValue({
      notebook_id: 'notebook:9',
      name: 'Mine',
      sources: 0,
      notes: 0,
      artifacts: 0,
      chat_sessions: 0,
      files: 0,
    })
    wrap(
      <DuplicateNotebookDialog open onOpenChange={() => {}} notebookId="notebook:1" notebookName="Physics" />
    )
    fireEvent.change(screen.getByLabelText('collab.gallery.copyName'), { target: { value: ' Mine ' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'collab.gallery.includeChats' }))
    fireEvent.click(screen.getByRole('button', { name: 'collab.gallery.makeCopy' }))
    await waitFor(() =>
      expect(galleryApi.duplicate).toHaveBeenCalledWith('notebook:1', {
        name: 'Mine',
        include_chats: false,
      })
    )
  })
})

describe('PublicGalleryPage', () => {
  it('lists published entries by their share links', async () => {
    vi.mocked(galleryApi.publicGallery).mockResolvedValue({
      title: 'Our library',
      entries: [
        { title: 'Physics notes', summary: 'What we learned', notebook_name: 'Physics', pinned: true, url_path: '/shared/onl_x' },
      ],
    })
    wrap(<PublicGalleryPage />)
    expect(await screen.findByText('Our library')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Physics notes/ })).toHaveAttribute('href', '/shared/onl_x')
  })

  it('says the gallery is not available while it is off', async () => {
    vi.mocked(galleryApi.publicGallery).mockRejectedValue(new Error('404'))
    wrap(<PublicGalleryPage />)
    expect(await screen.findByText('collab.gallery.publicOffTitle')).toBeInTheDocument()
  })
})
