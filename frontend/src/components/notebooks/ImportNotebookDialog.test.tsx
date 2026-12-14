import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ImportNotebookDialog } from './ImportNotebookDialog'
import { portabilityApi } from '@/lib/api/portability'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { NotebookImportResponse } from '@/lib/types/portability'

const push = vi.fn()

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push }),
}))

vi.mock('@/lib/api/portability', () => ({
  portabilityApi: { importNotebook: vi.fn(), exportNotebook: vi.fn() },
}))

vi.mock('@/lib/api/organization', () => ({
  mergeApi: { mergeInto: vi.fn() },
}))

const imported: NotebookImportResponse = {
  notebook_id: 'notebook:new',
  notebook_name: 'Imported research',
  kind: 'files',
  artifacts: 0,
  flashcards: 0,
  sources: 3,
  notes: 2,
  insights: 0,
  chat_sessions: 0,
  files: 3,
  queued_for_embedding: 2,
  queued_for_processing: 3,
  skipped: ['slides.key'],
  warnings: ['1 note had no title'],
}

let queryClient: QueryClient
const onOpenChange = vi.fn()

function renderDialog() {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <ImportNotebookDialog open onOpenChange={onOpenChange} />
    </QueryClientProvider>
  )
  return view
}

const zip = new File(['zip'], 'notebooklm-export.zip', { type: 'application/zip' })
const chooseFile = () =>
  fireEvent.change(screen.getByLabelText('portability.importFile'), { target: { files: [zip] } })

describe('ImportNotebookDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('explains what can be imported and needs a file first', () => {
    renderDialog()

    expect(screen.getByText('portability.importDesc')).toBeInTheDocument()
    expect(screen.getByText('portability.importEmbeddingNote')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'portability.importAction' })).toBeDisabled()
  })

  it('imports the file, shows what came in and opens the new notebook', async () => {
    vi.mocked(portabilityApi.importNotebook).mockResolvedValue(imported)
    renderDialog()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')

    chooseFile()
    fireEvent.change(screen.getByLabelText('portability.importName'), { target: { value: '  My import ' } })
    fireEvent.click(screen.getByRole('button', { name: 'portability.importAction' }))

    await waitFor(() => expect(portabilityApi.importNotebook).toHaveBeenCalledWith(zip, 'My import'))

    const result = await screen.findByTestId('import-result')
    expect(within(result).getByText('portability.importCounts')).toBeInTheDocument()
    expect(within(result).getByText('portability.importQueued')).toBeInTheDocument()
    expect(within(result).getByText('slides.key')).toBeInTheDocument()
    expect(within(result).getByText('1 note had no title')).toBeInTheDocument()
    expect(invalidate).toHaveBeenCalledWith({ queryKey: QUERY_KEYS.notebooks })

    fireEvent.click(screen.getByRole('button', { name: 'portability.openNotebook' }))
    expect(push).toHaveBeenCalledWith('/notebooks/notebook%3Anew')
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('leaves the name out when none was typed', async () => {
    vi.mocked(portabilityApi.importNotebook).mockResolvedValue(imported)
    renderDialog()

    chooseFile()
    fireEvent.click(screen.getByRole('button', { name: 'portability.importAction' }))

    await waitFor(() => expect(portabilityApi.importNotebook).toHaveBeenCalledWith(zip, undefined))
  })

  it("shows the server's reason when the file is refused", async () => {
    vi.mocked(portabilityApi.importNotebook).mockRejectedValue({
      response: { status: 400, data: { detail: 'The zip contains no importable files' } },
    })
    renderDialog()

    chooseFile()
    fireEvent.click(screen.getByRole('button', { name: 'portability.importAction' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('The zip contains no importable files')
    expect(screen.queryByTestId('import-result')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'portability.importAction' })).toBeEnabled()
  })
})
