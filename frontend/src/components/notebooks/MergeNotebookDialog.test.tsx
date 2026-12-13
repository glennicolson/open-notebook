import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { MergeNotebookDialog } from './MergeNotebookDialog'
import { mergeApi } from '@/lib/api/organization'
import { notebooksApi } from '@/lib/api/notebooks'
import { NotebookResponse } from '@/lib/types/api'

vi.mock('@/lib/api/organization', () => ({
  mergeApi: { mergeInto: vi.fn() },
}))

vi.mock('@/lib/api/portability', () => ({
  portabilityApi: {},
}))

vi.mock('@/lib/api/notebooks', () => ({
  notebooksApi: { list: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

// Radix Select needs pointer APIs jsdom lacks; a native select stands in.
vi.mock('@/components/ui/select', () => ({
  Select: ({
    value,
    onValueChange,
    disabled,
    children,
  }: {
    value: string
    onValueChange: (value: string) => void
    disabled?: boolean
    children: React.ReactNode
  }) => (
    <select
      aria-label="other notebook"
      value={value}
      disabled={disabled}
      onChange={(event) => onValueChange(event.target.value)}
    >
      <option value="" />
      {children}
    </select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => (
    <option value={value}>{children}</option>
  ),
}))

const notebook = (id: string, name: string, archived = false): NotebookResponse => ({
  id,
  name,
  description: '',
  archived,
  created: '2026-01-01T00:00:00Z',
  updated: '2026-01-02T00:00:00Z',
  source_count: 0,
  note_count: 0,
})

const onOpenChange = vi.fn()
let queryClient: QueryClient

function renderDialog() {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MergeNotebookDialog open onOpenChange={onOpenChange} targetId="notebook:target" targetName="Target" />
    </QueryClientProvider>
  )
}

describe('MergeNotebookDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(notebooksApi.list).mockImplementation(async (params) =>
      params?.archived
        ? [notebook('notebook:old', 'Old', true)]
        : [notebook('notebook:target', 'Target'), notebook('notebook:other', 'Other')]
    )
    vi.mocked(mergeApi.mergeInto).mockResolvedValue({
      notebook_id: 'notebook:target',
      merged_notebook_id: 'notebook:other',
      sources_moved: 4,
      sources_already_present: 1,
      notes_moved: 2,
      chat_sessions_moved: 1,
      merged_notebook_deleted: false,
    })
  })

  it('offers every other notebook, archived ones included, but never the target', async () => {
    renderDialog()

    expect(await screen.findByRole('option', { name: 'Other' })).toBeInTheDocument()
    expect(await screen.findByRole('option', { name: 'Old' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Target' })).not.toBeInTheDocument()
    expect(screen.getByText('organization.mergeExplanation')).toBeInTheDocument()
  })

  it('keeps the other notebook unless deleting it was ticked', async () => {
    renderDialog()
    await screen.findByRole('option', { name: 'Other' })

    const confirm = screen.getByRole('button', { name: 'organization.mergeConfirm' })
    expect(confirm).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: 'organization.mergeDeleteOther' })).not.toBeChecked()

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'notebook:other' } })
    fireEvent.click(confirm)

    await waitFor(() =>
      expect(mergeApi.mergeInto).toHaveBeenCalledWith('notebook:target', {
        source_notebook_id: 'notebook:other',
        delete_source_notebook: false,
      })
    )
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('organization.mergeSuccess', {
        description: 'organization.mergeSuccessDetail',
      })
    )
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('asks the server to delete the other notebook when ticked, and refreshes what moved', async () => {
    renderDialog()
    await screen.findByRole('option', { name: 'Other' })
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'notebook:other' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'organization.mergeDeleteOther' }))
    fireEvent.click(screen.getByRole('button', { name: 'organization.mergeConfirm' }))

    await waitFor(() =>
      expect(mergeApi.mergeInto).toHaveBeenCalledWith('notebook:target', {
        source_notebook_id: 'notebook:other',
        delete_source_notebook: true,
      })
    )
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    const invalidated = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
    expect(invalidated).toEqual(
      expect.arrayContaining(['["notebooks"]', '["sources"]', '["notes"]', '["notebook-chat"]'])
    )
  })

  it('says so when there is nothing to merge', async () => {
    vi.mocked(notebooksApi.list).mockImplementation(async (params) =>
      params?.archived ? [] : [notebook('notebook:target', 'Target')]
    )
    renderDialog()

    expect(await screen.findByText('organization.mergeNoOther')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'organization.mergeConfirm' })).toBeDisabled()
  })

  it('keeps the dialog open and reports a failed merge', async () => {
    vi.mocked(mergeApi.mergeInto).mockRejectedValue({
      response: { status: 400, data: { detail: 'Cannot merge a notebook into itself' } },
    })
    renderDialog()
    await screen.findByRole('option', { name: 'Other' })

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'notebook:other' } })
    fireEvent.click(screen.getByRole('button', { name: 'organization.mergeConfirm' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Cannot merge a notebook into itself'))
    expect(onOpenChange).not.toHaveBeenCalled()
  })
})
