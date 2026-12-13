import { useState } from 'react'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TagEditor, TagEditorDialog } from './TagEditor'
import { ItemTagChips } from './TagChips'
import { TagFilter } from './TagFilter'
import { tagsApi } from '@/lib/api/organization'
import { Tag } from '@/lib/types/organization'

vi.mock('@/lib/api/organization', () => ({
  tagsApi: {
    list: vi.fn(),
    assignments: vi.fn(),
    setForItem: vi.fn(),
  },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const tag = (name: string): Tag => ({
  id: `tag:${name}`,
  name,
  color: null,
  notebook_count: 0,
  source_count: 0,
  note_count: 0,
})

function withClient(ui: React.ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

function Editor({ initial = [], suggestions = [] }: { initial?: string[]; suggestions?: string[] }) {
  const [tags, setTags] = useState(initial)
  return (
    <>
      <TagEditor value={tags} onChange={setTags} suggestions={suggestions} />
      <output data-testid="tags">{tags.join('|')}</output>
    </>
  )
}

const input = () => screen.getByLabelText('organization.addTag')
const current = () => screen.getByTestId('tags').textContent

describe('TagEditor', () => {
  it('adds a tag on Enter or comma, lower-cased as the server stores it', () => {
    render(<Editor />)

    fireEvent.change(input(), { target: { value: '  Physics ' } })
    fireEvent.keyDown(input(), { key: 'Enter' })
    expect(current()).toBe('physics')
    expect(input()).toHaveValue('')

    fireEvent.change(input(), { target: { value: 'Draft' } })
    fireEvent.keyDown(input(), { key: ',' })
    expect(current()).toBe('physics|draft')
  })

  it('ignores a tag that is already there', () => {
    render(<Editor initial={['physics']} />)

    fireEvent.change(input(), { target: { value: 'PHYSICS' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.add' }))

    expect(current()).toBe('physics')
  })

  it('removes a tag with its button, and the last one with Backspace', () => {
    render(<Editor initial={['physics', 'draft', 'history']} />)

    const chips = screen.getByRole('list', { name: 'organization.tags' })
    fireEvent.click(within(chips).getAllByRole('button', { name: 'organization.removeTag' })[0])
    expect(current()).toBe('draft|history')

    fireEvent.keyDown(input(), { key: 'Backspace' })
    expect(current()).toBe('draft')
  })

  it('offers existing tags that are not on the item yet', () => {
    render(<Editor initial={['physics']} suggestions={['physics', 'history', 'draft']} />)

    expect(screen.queryByRole('button', { name: 'physics' })).not.toBeInTheDocument()
    fireEvent.change(input(), { target: { value: 'his' } })
    expect(screen.queryByRole('button', { name: 'draft' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'history' }))
    expect(current()).toBe('physics|history')
  })
})

describe('TagEditorDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(tagsApi.list).mockResolvedValue([tag('physics'), tag('history')])
    vi.mocked(tagsApi.assignments).mockResolvedValue({ 'source:1': ['physics'] })
    vi.mocked(tagsApi.setForItem).mockResolvedValue([])
  })

  it("saves the item's edited tags", async () => {
    const onOpenChange = vi.fn()
    withClient(
      <TagEditorDialog open onOpenChange={onOpenChange} itemId="source:1" itemType="source" itemName="Paper" />
    )

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Paper')).toBeInTheDocument()
    // The item's current tags load into the editor.
    await within(dialog).findByText('physics')
    expect(tagsApi.assignments).toHaveBeenCalledWith('source')

    fireEvent.click(await within(dialog).findByRole('button', { name: 'history' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))

    await waitFor(() => expect(tagsApi.setForItem).toHaveBeenCalledWith('source:1', ['physics', 'history']))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('closes without a request when nothing was changed', async () => {
    const onOpenChange = vi.fn()
    withClient(
      <TagEditorDialog open onOpenChange={onOpenChange} itemId="source:1" itemType="source" itemName="Paper" />
    )

    fireEvent.click(await screen.findByRole('button', { name: 'common.save' }))

    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(tagsApi.setForItem).not.toHaveBeenCalled()
  })

  // The sources page navigates on Enter from a window listener; typing a tag
  // must not trigger it.
  it('keeps typing in the dialog away from page-level shortcuts', async () => {
    const pageShortcut = vi.fn()
    window.addEventListener('keydown', pageShortcut)
    try {
      withClient(
        <TagEditorDialog open onOpenChange={vi.fn()} itemId="source:1" itemType="source" itemName="Paper" />
      )
      const field = await screen.findByLabelText('organization.addTag')
      fireEvent.change(field, { target: { value: 'new' } })
      fireEvent.keyDown(field, { key: 'Enter' })

      expect(pageShortcut).not.toHaveBeenCalled()
      expect(await screen.findByText('new')).toBeInTheDocument()
    } finally {
      window.removeEventListener('keydown', pageShortcut)
    }
  })
})

describe('ItemTagChips', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(tagsApi.assignments).mockResolvedValue({ 'notebook:1': ['physics', 'draft'] })
  })

  it("shows the item's tags from the shared assignments map", async () => {
    withClient(
      <>
        <ItemTagChips itemId="notebook:1" type="notebook" />
        <ItemTagChips itemId="notebook:2" type="notebook" />
      </>
    )

    const chips = await screen.findByRole('list', { name: 'organization.tags' })
    expect(within(chips).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['physics', 'draft'])
    // One request for the whole list, and nothing rendered for the untagged item.
    expect(tagsApi.assignments).toHaveBeenCalledTimes(1)
    expect(screen.getAllByRole('list')).toHaveLength(1)
  })
})

describe('TagFilter', () => {
  it('stays hidden until a tag exists', async () => {
    vi.mocked(tagsApi.list).mockResolvedValue([])
    const { container } = withClient(<TagFilter value={null} onChange={vi.fn()} />)

    await waitFor(() => expect(tagsApi.list).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows a labelled picker once tags exist', async () => {
    vi.mocked(tagsApi.list).mockResolvedValue([tag('physics')])
    withClient(<TagFilter value={null} onChange={vi.fn()} />)

    expect(await screen.findByRole('combobox', { name: 'organization.filterByTag' })).toBeInTheDocument()
  })
})
