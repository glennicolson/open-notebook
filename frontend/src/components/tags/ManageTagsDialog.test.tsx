import { useState } from 'react'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { ManageTagsDialog } from './ManageTagsDialog'
import { TagFilter } from './TagFilter'
import { tagsApi } from '@/lib/api/organization'
import { Tag } from '@/lib/types/organization'

vi.mock('@/lib/api/organization', () => ({
  tagsApi: {
    list: vi.fn(),
    assignments: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
  },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const tag = (name: string, counts: Partial<Tag> = {}): Tag => ({
  id: `tag:${name}`,
  name,
  color: null,
  notebook_count: 0,
  source_count: 0,
  note_count: 0,
  ...counts,
})

function withClient(ui: React.ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

const renderDialog = () => withClient(<ManageTagsDialog open onOpenChange={vi.fn()} />)

/** The list row of one tag. */
const row = async (name: string) => (await screen.findByText(name)).closest('li') as HTMLElement

const nameField = () => screen.getByLabelText(/common\.name/)

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(tagsApi.list).mockResolvedValue([tag('history'), tag('physics', { source_count: 2 })])
  vi.mocked(tagsApi.assignments).mockResolvedValue({})
  vi.mocked(tagsApi.update).mockResolvedValue(tag('science'))
  vi.mocked(tagsApi.delete).mockResolvedValue(undefined)
})

describe('ManageTagsDialog', () => {
  it('lists every tag with rename and delete actions', async () => {
    renderDialog()

    expect(await screen.findByRole('heading', { name: 'organization.manageTags' })).toBeInTheDocument()
    const list = await screen.findByRole('list', { name: 'organization.tags' })
    const rows = within(list).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    for (const item of rows) {
      expect(within(item).getByText('organization.tagUsage')).toBeInTheDocument()
      expect(within(item).getByRole('button', { name: 'organization.renameTag' })).toBeEnabled()
      expect(within(item).getByRole('button', { name: 'organization.deleteTag' })).toBeEnabled()
    }
  })

  it('says so when there are no tags', async () => {
    vi.mocked(tagsApi.list).mockResolvedValue([])
    renderDialog()

    expect(await screen.findByText('organization.noTagsYet')).toBeInTheDocument()
  })

  it('renames a tag with the new name, lower-cased as the server stores it', async () => {
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.renameTag' }))
    expect(nameField()).toHaveValue('physics')

    fireEvent.change(nameField(), { target: { value: '  Science ' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() => expect(tagsApi.update).toHaveBeenCalledWith('tag:physics', { name: 'science' }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('organization.tagRenamed'))
    // Back on the list, which is read again because names changed.
    expect(await screen.findByRole('heading', { name: 'organization.manageTags' })).toBeInTheDocument()
    await waitFor(() => expect(tagsApi.list).toHaveBeenCalledTimes(2))
  })

  it('submits the rename on Enter without reaching page-level shortcuts', async () => {
    const pageShortcut = vi.fn()
    window.addEventListener('keydown', pageShortcut)
    try {
      renderDialog()
      fireEvent.click(within(await row('history')).getByRole('button', { name: 'organization.renameTag' }))

      fireEvent.change(nameField(), { target: { value: 'ancient history' } })
      fireEvent.keyDown(nameField(), { key: 'Enter' })
      fireEvent.submit(nameField().closest('form') as HTMLFormElement)

      await waitFor(() =>
        expect(tagsApi.update).toHaveBeenCalledWith('tag:history', { name: 'ancient history' })
      )
      expect(pageShortcut).not.toHaveBeenCalled()
    } finally {
      window.removeEventListener('keydown', pageShortcut)
    }
  })

  it('goes back without a request when the name is unchanged', async () => {
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.renameTag' }))
    fireEvent.change(nameField(), { target: { value: 'PHYSICS' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(await screen.findByRole('heading', { name: 'organization.manageTags' })).toBeInTheDocument()
    expect(tagsApi.update).not.toHaveBeenCalled()
  })

  it('does not save an empty name', async () => {
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.renameTag' }))
    fireEvent.change(nameField(), { target: { value: '   ' } })

    expect(screen.getByRole('button', { name: 'common.save' })).toBeDisabled()
  })

  it('reports a name another tag already has, translated, and stays on the form', async () => {
    vi.mocked(tagsApi.update).mockRejectedValue({
      response: { status: 409, data: { detail: 'A tag with this name already exists' } },
    })
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.renameTag' }))
    fireEvent.change(nameField(), { target: { value: 'history' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('organization.tagNameTaken'))
    expect(toast.success).not.toHaveBeenCalled()
    expect(nameField()).toHaveValue('history')
    await waitFor(() => expect(screen.getByRole('button', { name: 'common.save' })).toBeEnabled())
  })

  it("shows the server's reason for any other rename failure", async () => {
    vi.mocked(tagsApi.update).mockRejectedValue({
      response: { status: 400, data: { detail: 'Tag name is longer than 48 characters' } },
    })
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.renameTag' }))
    fireEvent.change(nameField(), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Tag name is longer than 48 characters')
    )
  })

  it('asks for confirmation before deleting a tag', async () => {
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.deleteTag' }))

    const confirm = await screen.findByRole('alertdialog')
    expect(within(confirm).getByText('organization.deleteTagConfirm')).toBeInTheDocument()
    // Nothing is deleted until the user confirms.
    expect(tagsApi.delete).not.toHaveBeenCalled()

    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))

    await waitFor(() => expect(tagsApi.delete).toHaveBeenCalledWith('tag:physics'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('organization.tagDeleted'))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    await waitFor(() => expect(tagsApi.list).toHaveBeenCalledTimes(2))
  })

  it('keeps the tag when the confirmation is cancelled', async () => {
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.deleteTag' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.cancel' }))

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(tagsApi.delete).not.toHaveBeenCalled()
  })

  it('reports a failed delete', async () => {
    vi.mocked(tagsApi.delete).mockRejectedValue({ response: { status: 500, data: {} } })
    renderDialog()

    fireEvent.click(within(await row('physics')).getByRole('button', { name: 'organization.deleteTag' }))
    const confirm = await screen.findByRole('alertdialog')
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toast.success).not.toHaveBeenCalled()
  })
})

describe('TagFilter tag management', () => {
  function Filter({ initial = null }: { initial?: string | null }) {
    const [value, setValue] = useState<string | null>(initial)
    return (
      <>
        <TagFilter value={value} onChange={setValue} />
        <output data-testid="filter">{value ?? 'none'}</output>
      </>
    )
  }

  it('opens the manage dialog from the button next to the filter', async () => {
    withClient(<Filter />)

    fireEvent.click(await screen.findByRole('button', { name: 'organization.manageTags' }))

    expect(await screen.findByRole('heading', { name: 'organization.manageTags' })).toBeInTheDocument()
    expect(await screen.findByText('physics')).toBeInTheDocument()
  })

  it('stops filtering by a tag that was deleted, and keeps the dialog open on the last one', async () => {
    // The list is read again whenever a component using it mounts, so it
    // answers from what the server would hold at that moment.
    let deleted = false
    vi.mocked(tagsApi.list).mockImplementation(async () => (deleted ? [] : [tag('physics')]))
    vi.mocked(tagsApi.delete).mockImplementation(async () => {
      deleted = true
    })
    withClient(<Filter initial="physics" />)

    fireEvent.click(await screen.findByRole('button', { name: 'organization.manageTags' }))
    fireEvent.click(await screen.findByRole('button', { name: 'organization.deleteTag' }))
    fireEvent.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'common.delete' })
    )

    await waitFor(() => expect(tagsApi.delete).toHaveBeenCalledWith('tag:physics'))
    await waitFor(() => expect(screen.getByTestId('filter')).toHaveTextContent('none'))
    // The filter is hidden with no tags left; the dialog the user is in stays.
    expect(await screen.findByText('organization.noTagsYet')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'organization.filterByTag' })).not.toBeInTheDocument()
  })
})
