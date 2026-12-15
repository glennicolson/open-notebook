import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { FolderDropDialog } from './FolderDropDialog'
import { sourcesApi } from '@/lib/api/sources'
import { tagsApi } from '@/lib/api/organization'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/api/sources', () => ({ sourcesApi: { upload: vi.fn() } }))
vi.mock('@/lib/api/organization', () => ({ tagsApi: { setForItem: vi.fn() } }))

const upload = vi.mocked(sourcesApi.upload)
const setTags = vi.mocked(tagsApi.setForItem)

function fileAt(path: string): File {
  const file = new File(['x'], path.split('/').pop() ?? path)
  Object.defineProperty(file, 'webkitRelativePath', { value: path })
  return file
}

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <FolderDropDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />
    </QueryClientProvider>
  )
}

describe('FolderDropDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('uploads each supported file of a picked folder and tags it with its folders', async () => {
    let n = 0
    upload.mockImplementation(async () => ({ id: `source:s${++n}` }) as never)
    setTags.mockResolvedValue([])
    renderDialog()
    const input = screen.getByTestId('folder-input')
    expect(input).toHaveAttribute('webkitdirectory')
    fireEvent.change(input, {
      target: {
        files: [fileAt('Research/2024/paper.pdf'), fileAt('Research/notes.md'), fileAt('Research/tool.exe'), fileAt('Research/.hidden/x.md')],
      },
    })
    await waitFor(() => expect(screen.getByText('sourcesBatch.folderProgress')).toBeInTheDocument())
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2))
    expect(upload).toHaveBeenCalledWith(expect.any(File), 'notebook:n1')
    await waitFor(() => expect(setTags).toHaveBeenCalledTimes(2))
    expect(setTags).toHaveBeenCalledWith('source:s1', ['Research', 'Research/2024'])
    expect(setTags).toHaveBeenCalledWith('source:s2', ['Research'])
    expect(screen.getByText('sourcesBatch.folderSkipped')).toBeInTheDocument()
  })

  it('lists files that failed to upload', async () => {
    upload.mockRejectedValue(new Error('too large'))
    renderDialog()
    fireEvent.change(screen.getByTestId('folder-input'), { target: { files: [fileAt('Big/video.mp4')] } })
    await waitFor(() => expect(screen.getByText('Big/video.mp4')).toBeInTheDocument())
    expect(screen.getByText('sourcesBatch.folderFailed')).toBeInTheDocument()
    expect(setTags).not.toHaveBeenCalled()
  })
})
