import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SourceDetailContent } from './SourceDetailContent'
import { sourcesApi } from '@/lib/api/sources'
import { sourceMediaApi } from '@/lib/api/source-media'
import { SourceDetailResponse } from '@/lib/types/api'

// Citations opened in the original: PDF view with the passage, media player
// at the passage's timestamp. useTranslation is mocked globally (t = key).

vi.mock('@/lib/api/sources', () => ({ sourcesApi: { get: vi.fn() } }))
vi.mock('@/lib/api/source-media', () => ({
  sourceMediaApi: { getTiming: vi.fn(), getMediaBlob: vi.fn() },
}))
vi.mock('@/lib/api/insights', () => ({
  insightsApi: { listForSource: vi.fn().mockResolvedValue([]), create: vi.fn(), waitForCommand: vi.fn() },
}))
vi.mock('@/lib/api/transformations', () => ({
  transformationsApi: { list: vi.fn().mockResolvedValue([]) },
}))
vi.mock('@/lib/api/embedding', () => ({ embeddingApi: { embedSource: vi.fn() } }))
vi.mock('@/components/sources/SourceInsightDialog', () => ({ SourceInsightDialog: () => null }))
vi.mock('@/components/sources/NotebookAssociations', () => ({ NotebookAssociations: () => null }))
vi.mock('@/components/ui/tabs', () => ({
  Tabs: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
  TabsList: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
  TabsTrigger: ({ children }: React.PropsWithChildren) => <button>{children}</button>,
  TabsContent: ({ children }: React.PropsWithChildren) => <div>{children}</div>,
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const pdfViewer = vi.fn()
vi.mock('@/components/pdf/PdfPassageViewer', () => ({
  PdfPassageViewer: (props: { passage: string; onFallback: (reason: string) => void }) => {
    pdfViewer(props)
    return (
      <div data-testid="pdf-viewer">
        <button onClick={() => props.onFallback('not-found')}>fallback</button>
      </div>
    )
  },
}))

const player = vi.fn()
vi.mock('@/components/media/TimestampedPlayer', () => ({
  TimestampedPlayer: (props: { kind: string; initialTime?: number | null }) => {
    player(props)
    return <div data-testid="player">{props.kind}</div>
  },
}))

const fullText = 'Intro line.\n\nThe lamp was first lit in 1874 by the keeper of the light.'
const start = fullText.indexOf('first lit')
const highlight = { start, end: start + 'first lit in 1874'.length }

function source(asset: SourceDetailResponse['asset']): SourceDetailResponse {
  return {
    id: 'source:orig',
    title: 'Original source',
    asset,
    embedded: false,
    embedded_chunks: 0,
    insights_count: 0,
    created: '2026-01-01T00:00:00Z',
    updated: '2026-01-01T00:00:00Z',
    full_text: fullText,
    file_available: true,
  } as SourceDetailResponse
}

function renderWith(h: { start: number; end: number } | null) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <SourceDetailContent sourceId="source:orig" highlight={h} />
    </QueryClientProvider>
  )
}

describe('SourceDetailContent: citations in the original', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('opens a cited PDF passage in the original PDF, with a toggle back to the text', async () => {
    vi.mocked(sourcesApi.get).mockResolvedValue(source({ file_path: '/uploads/report.pdf', url: undefined }))
    const { container } = renderWith(highlight)

    await screen.findByTestId('pdf-viewer')
    expect(pdfViewer).toHaveBeenLastCalledWith(expect.objectContaining({ passage: 'first lit in 1874' }))
    expect(container.querySelector('mark[data-citation-highlight]')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'chatFeatures.media.extractedText' }))
    await waitFor(() => expect(container.querySelector('mark[data-citation-highlight]')).not.toBeNull())
    expect(screen.queryByTestId('pdf-viewer')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'chatFeatures.media.originalPdf' }))
    expect(await screen.findByTestId('pdf-viewer')).toBeInTheDocument()
    expect(sourceMediaApi.getTiming).not.toHaveBeenCalled()
  })

  it('falls back to the text view with a notice when the passage is not in the PDF', async () => {
    vi.mocked(sourcesApi.get).mockResolvedValue(source({ file_path: '/uploads/report.pdf', url: undefined }))
    const { container } = renderWith(highlight)

    fireEvent.click(await screen.findByRole('button', { name: 'fallback' }))
    expect(await screen.findByText('chatFeatures.media.pdfFallback')).toBeInTheDocument()
    expect(container.querySelector('mark[data-citation-highlight]')).not.toBeNull()
  })

  it('shows no PDF view without a highlighted passage', async () => {
    vi.mocked(sourcesApi.get).mockResolvedValue(source({ file_path: '/uploads/report.pdf', url: undefined }))
    renderWith(null)
    await screen.findByText('Original source')
    expect(screen.queryByTestId('pdf-viewer')).toBeNull()
    expect(screen.queryByRole('button', { name: 'chatFeatures.media.originalPdf' })).toBeNull()
  })

  it('starts the player of an audio source at the cited passage', async () => {
    vi.mocked(sourcesApi.get).mockResolvedValue(source({ file_path: '/uploads/talk.mp3', url: undefined }))
    vi.mocked(sourceMediaApi.getTiming).mockResolvedValue({
      source_id: 'source:orig',
      kind: 'audio',
      media_url: null,
      segments: [{ start: 0, end: 80, text: 'x' }],
      timestamp: 75,
    })
    renderWith(highlight)

    await waitFor(() =>
      expect(player).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'audio', initialTime: 75 }))
    )
    expect(sourceMediaApi.getTiming).toHaveBeenCalledWith('source:orig', highlight)
    expect(screen.getByRole('button', { name: 'chatFeatures.media.playFrom' })).toHaveTextContent('1:15')
  })

  it('opens a YouTube source at the cited second', async () => {
    vi.mocked(sourcesApi.get).mockResolvedValue(
      source({ file_path: undefined, url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ' })
    )
    vi.mocked(sourceMediaApi.getTiming).mockResolvedValue({
      source_id: 'source:orig',
      kind: 'youtube',
      media_url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      segments: [{ start: 0, end: 80, text: 'x' }],
      timestamp: 754,
    })
    const { container } = renderWith(highlight)

    const link = await screen.findByRole('link', { name: 'chatFeatures.media.openAt' })
    expect(link).toHaveAttribute('href', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=754s')
    expect(container.querySelector('iframe')?.getAttribute('src')).toBe(
      'https://www.youtube.com/embed/dQw4w9WgXcQ?start=754'
    )
  })
})
