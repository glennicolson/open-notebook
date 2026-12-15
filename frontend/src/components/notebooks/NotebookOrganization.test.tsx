import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { useNotebookOrganization } from './NotebookOrganization'
import { ManageCollectionsDialog } from './ManageCollectionsDialog'
import { collectionsApi, tagsApi } from '@/lib/api/organization'
import { notebooksApi } from '@/lib/api/notebooks'

// Radix form controls measure themselves via ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

vi.mock('@/lib/api/organization', () => ({
  tagsApi: { list: vi.fn(), assignments: vi.fn() },
  collectionsApi: { list: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
  mergeApi: {},
}))

vi.mock('@/lib/api/portability', () => ({
  portabilityApi: { importNotebook: vi.fn() },
}))

vi.mock('@/lib/api/notebooks', () => ({
  notebooksApi: { list: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

// Radix Select needs pointer APIs jsdom lacks; a native select stands in,
// named by its trigger's aria-label.
vi.mock('@/components/ui/select', async () => {
  const React = await import('react')
  const findLabel = (children: React.ReactNode): string | undefined => {
    let label: string | undefined
    React.Children.forEach(children, (child) => {
      if (React.isValidElement<{ 'aria-label'?: string }>(child) && child.props['aria-label']) {
        label = child.props['aria-label']
      }
    })
    return label
  }
  return {
    Select: ({
      value,
      onValueChange,
      children,
    }: {
      value: string
      onValueChange: (value: string) => void
      children: React.ReactNode
    }) => (
      <select
        aria-label={findLabel(children)}
        value={value}
        onChange={(event) => onValueChange(event.target.value)}
      >
        {children}
      </select>
    ),
    SelectTrigger: () => null,
    SelectValue: () => null,
    SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => (
      <option value={value}>{children}</option>
    ),
  }
})

const notebooks = [
  { id: 'notebook:1', name: 'Research' },
  { id: 'notebook:2', name: 'Teaching' },
  { id: 'notebook:3', name: 'Travel' },
]

const tag = (name: string) => ({
  id: `tag:${name}`,
  name,
  color: null,
  notebook_count: 1,
  source_count: 0,
  note_count: 0,
})

function withClient(ui: React.ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

function NotebooksToolbar() {
  const organization = useNotebookOrganization()
  return (
    <>
      {organization.filters}
      <ul aria-label="visible notebooks">
        {notebooks.filter(organization.matches).map((notebook) => (
          <li key={notebook.id}>{notebook.name}</li>
        ))}
      </ul>
      <output data-testid="filtering">{String(organization.isFiltering)}</output>
      {organization.dialogs}
    </>
  )
}

const visible = () =>
  within(screen.getByRole('list', { name: 'visible notebooks' }))
    .queryAllByRole('listitem')
    .map((item) => item.textContent)

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(tagsApi.list).mockResolvedValue([tag('physics')])
  vi.mocked(tagsApi.assignments).mockResolvedValue({ 'notebook:1': ['physics'], 'notebook:2': ['physics'] })
  vi.mocked(collectionsApi.list).mockResolvedValue([
    { id: 'collection:1', name: 'Thesis', description: 'PhD work', notebook_ids: ['notebook:2', 'notebook:3'], parent_id: null, position: 0 },
  ])
  vi.mocked(notebooksApi.list).mockResolvedValue(
    notebooks as Awaited<ReturnType<typeof notebooksApi.list>>
  )
})

describe('useNotebookOrganization', () => {
  it('filters notebooks by tag, by collection, and by both', async () => {
    withClient(<NotebooksToolbar />)
    expect(visible()).toEqual(['Research', 'Teaching', 'Travel'])
    expect(screen.getByTestId('filtering')).toHaveTextContent('false')

    fireEvent.change(await screen.findByRole('combobox', { name: 'organization.filterByTag' }), {
      target: { value: 'physics' },
    })
    expect(visible()).toEqual(['Research', 'Teaching'])
    expect(screen.getByTestId('filtering')).toHaveTextContent('true')

    fireEvent.change(await screen.findByRole('combobox', { name: 'organization.filterByCollection' }), {
      target: { value: 'collection:1' },
    })
    expect(visible()).toEqual(['Teaching'])

    fireEvent.change(screen.getByRole('combobox', { name: 'organization.filterByTag' }), {
      target: { value: '__all__' },
    })
    expect(visible()).toEqual(['Teaching', 'Travel'])
  })

  it('opens the collections and import dialogs from its buttons', async () => {
    withClient(<NotebooksToolbar />)

    fireEvent.click(screen.getByRole('button', { name: 'organization.manageCollections' }))
    expect(await screen.findByRole('heading', { name: 'organization.collectionsTitle' })).toBeInTheDocument()
    // The footer button; the dialog's corner X carries the same name.
    fireEvent.click(screen.getAllByRole('button', { name: 'common.close' })[0])

    fireEvent.click(screen.getByRole('button', { name: 'portability.importNotebook' }))
    expect(await screen.findByRole('heading', { name: 'portability.importTitle' })).toBeInTheDocument()
  })
})

describe('ManageCollectionsDialog', () => {
  const renderDialog = () => withClient(<ManageCollectionsDialog open onOpenChange={vi.fn()} />)

  it('lists collections with their size', async () => {
    renderDialog()

    expect(await screen.findByText('Thesis')).toBeInTheDocument()
    expect(screen.getByText('PhD work')).toBeInTheDocument()
    expect(screen.getByText('organization.collectionNotebookCount')).toBeInTheDocument()
  })

  it('creates a collection with the chosen notebooks', async () => {
    vi.mocked(collectionsApi.create).mockResolvedValue({
      id: 'collection:2',
      name: 'Courses',
      description: '',
      notebook_ids: ['notebook:2'],
      parent_id: null,
      position: 0,
    })
    renderDialog()

    fireEvent.click(await screen.findByRole('button', { name: 'organization.newCollection' }))
    const save = screen.getByRole('button', { name: 'common.save' })
    expect(save).toBeDisabled()

    fireEvent.change(screen.getByLabelText(/common\.name/), { target: { value: ' Courses ' } })
    fireEvent.click(await screen.findByRole('checkbox', { name: /Teaching/ }))
    fireEvent.click(save)

    await waitFor(() =>
      expect(collectionsApi.create).toHaveBeenCalledWith({
        name: 'Courses',
        description: '',
        notebook_ids: ['notebook:2'],
      })
    )
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('organization.collectionCreated'))
    // Back on the list afterwards.
    expect(await screen.findByRole('heading', { name: 'organization.collectionsTitle' })).toBeInTheDocument()
  })

  it('renames a collection and keeps its members', async () => {
    vi.mocked(collectionsApi.update).mockResolvedValue({
      id: 'collection:1',
      name: 'Dissertation',
      description: 'PhD work',
      notebook_ids: ['notebook:2', 'notebook:3'],
      parent_id: null,
      position: 0,
    })
    renderDialog()

    fireEvent.click(await screen.findByRole('button', { name: 'organization.editCollection' }))
    expect(await screen.findByRole('checkbox', { name: /Travel/ })).toBeChecked()
    fireEvent.change(screen.getByLabelText(/common\.name/), { target: { value: 'Dissertation' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(collectionsApi.update).toHaveBeenCalledWith('collection:1', {
        name: 'Dissertation',
        description: 'PhD work',
        notebook_ids: ['notebook:2', 'notebook:3'],
      })
    )
  })

  it('reports a duplicate name and stays on the form', async () => {
    vi.mocked(collectionsApi.create).mockRejectedValue({
      response: { status: 409, data: { detail: 'A collection named "Thesis" already exists' } },
    })
    renderDialog()

    fireEvent.click(await screen.findByRole('button', { name: 'organization.newCollection' }))
    fireEvent.change(screen.getByLabelText(/common\.name/), { target: { value: 'Thesis' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('A collection named "Thesis" already exists')
    )
    expect(screen.getByLabelText(/common\.name/)).toHaveValue('Thesis')
  })

  it('deletes a collection only after confirmation', async () => {
    vi.mocked(collectionsApi.delete).mockResolvedValue(undefined)
    renderDialog()

    fireEvent.click(await screen.findByRole('button', { name: 'organization.deleteCollection' }))
    expect(collectionsApi.delete).not.toHaveBeenCalled()

    const confirm = await screen.findByRole('alertdialog')
    expect(within(confirm).getByText('organization.deleteCollectionConfirm')).toBeInTheDocument()
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))

    await waitFor(() => expect(collectionsApi.delete).toHaveBeenCalledWith('collection:1'))
  })
})
