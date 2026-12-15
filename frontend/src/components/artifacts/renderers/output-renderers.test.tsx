import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import type { Artifact, ArtifactFile } from '@/lib/types/artifacts'
import { ArtifactView } from './registry'
import { formatDuration } from './VideoRenderer'

const { file, exportArtifact, saveBlobResponse, openModal } = vi.hoisted(() => ({
  file: vi.fn(),
  exportArtifact: vi.fn(),
  saveBlobResponse: vi.fn(),
  openModal: vi.fn(),
}))
vi.mock('@/lib/api/artifacts', () => ({ artifactsApi: { file, export: exportArtifact } }))
vi.mock('@/lib/utils/download', async importOriginal => ({
  ...(await importOriginal<typeof import('@/lib/utils/download')>()),
  saveBlobResponse,
}))
vi.mock('@/lib/hooks/use-modal-manager', () => ({ useModalManager: () => ({ openModal }) }))
vi.mock('@/components/ui/markdown-renderer', () => ({
  MarkdownRenderer: ({ children }: { children: string }) => <pre data-testid="markdown">{children}</pre>,
}))

const passage = { source_id: 'source:s', quote: 'the quote', char_start: 4, char_end: 13 }
const asFile = (name: string, role: string, media_type = 'image/png'): ArtifactFile => ({ name, role, media_type, size: 10 })

const artifact = (overrides: Partial<Artifact>): Artifact => ({
  id: 'generated_artifact:a', notebook_id: 'notebook:n', type_name: 'x', type_title: 'X', title: 'An output',
  status: 'completed', output_format: 'json', renderer: 'json', source_ids: [], export_formats: [],
  created: '2026-01-01 00:00:00', updated: '2026-01-01 00:00:00', ...overrides,
})

function renderView(value: Artifact) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  return render(<ArtifactView artifact={value} />, { wrapper })
}

const createObjectURL = vi.fn()
const revokeObjectURL = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  let counter = 0
  createObjectURL.mockImplementation(() => `blob:test/${++counter}`)
  Object.assign(URL, { createObjectURL, revokeObjectURL })
  file.mockImplementation(async (_id: string, name: string) => new Blob([name], { type: 'image/png' }))
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('infographic renderer', () => {
  const infographic = artifact({
    renderer: 'infographic',
    files: [asFile('infographic.svg', 'svg', 'image/svg+xml')],
    meta: { note: 'no_image_model' },
    data: {
      title: 'Tides',
      key_numbers: [{ value: '2', label: 'tides a day', ...passage }],
      sections: [{ heading: 'Causes', text: 'The moon pulls.', ...passage }, { heading: 'Effects', text: 'Water moves.' }],
      takeaway: 'Plan by the tide table.',
    },
  })

  it('shows the SVG from an object URL once the file has loaded', async () => {
    renderView(infographic)
    expect(screen.getByRole('status')).toHaveTextContent('outputs.renderers.loadingFile')
    const image = await screen.findByRole('img', { name: 'Tides' })
    expect(image).toHaveAttribute('src', 'blob:test/1')
    expect(file).toHaveBeenCalledWith('generated_artifact:a', 'infographic.svg', undefined)
    expect(screen.getByRole('button', { name: 'outputs.renderers.downloadPng' })).toBeEnabled()
  })

  it('lists sections with passage links and notes a missing image model', () => {
    renderView(infographic)
    expect(screen.getByText('Causes')).toBeInTheDocument()
    expect(screen.getByText('Plan by the tide table.')).toBeInTheDocument()
    expect(screen.getByText('outputs.renderers.noImageModel')).toBeInTheDocument()
    const links = screen.getAllByRole('button', { name: 'artifacts.sourcePassage' })
    expect(links).toHaveLength(2)
    fireEvent.click(links[1])
    expect(openModal).toHaveBeenCalledWith('source', 'source:s', { start: 4, end: 13 })
  })

  it('says so when the file cannot be loaded', async () => {
    file.mockRejectedValue(new Error('gone'))
    renderView(infographic)
    expect(await screen.findByRole('alert')).toHaveTextContent('outputs.renderers.fileMissing')
  })

  it('revokes the object URL when it unmounts', async () => {
    const { unmount } = renderView(infographic)
    await screen.findByRole('img', { name: 'Tides' })
    unmount()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:test/1')
  })
})

describe('comic renderer', () => {
  it('shows the page image and the panel script', async () => {
    renderView(
      artifact({
        renderer: 'comic',
        files: [asFile('comic.png', 'page'), asFile('comic.pdf', 'pdf', 'application/pdf'), asFile('panel-1.png', 'panel')],
        meta: { failed_panels: 1 },
        data: {
          title: 'The keeper',
          style: 'ink',
          characters: [{ name: 'Ada', description: 'a lighthouse keeper' }],
          panels: [
            { scene: 'A dark coast', caption: 'Night falls.', dialogue: [{ speaker: 'Ada', text: 'Light the lamp!' }], ...passage },
            { scene: 'The lamp glows' },
          ],
        },
      })
    )
    expect(await screen.findByRole('img', { name: 'The keeper' })).toHaveAttribute('src', 'blob:test/1')
    expect(file).toHaveBeenCalledWith('generated_artifact:a', 'comic.png', undefined)
    expect(screen.getByText('outputs.renderers.failedPanels')).toBeInTheDocument()
    expect(screen.getByText('Night falls.')).toBeInTheDocument()
    expect(screen.getByText('Light the lamp!')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'artifacts.sourcePassage' })).toHaveLength(1)
  })
})

describe('video renderer', () => {
  it('plays the video with its poster, vertical for shorts, and lists the narration', async () => {
    renderView(
      artifact({
        renderer: 'video',
        files: [asFile('video.mp4', 'video', 'video/mp4'), asFile('poster.png', 'poster')],
        meta: { duration: 75, format: 'short', voice: 'alloy' },
        data: { title: 'Tides', slides: [{ title: 'Causes', bullets: ['Moon'], narration: 'The moon pulls the sea.', ...passage }] },
      })
    )
    const video = await screen.findByTestId('artifact-video')
    await waitFor(() => expect(video).toHaveAttribute('poster'))
    expect(video.getAttribute('src')).toMatch(/^blob:test\//)
    expect(video.className).toContain('aspect-[9/16]')
    expect(screen.getByText('The moon pulls the sea.')).toBeInTheDocument()
    expect(screen.getByText('outputs.renderers.narration')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'artifacts.sourcePassage' })).toBeInTheDocument()
  })

  it('formats durations', () => {
    expect(formatDuration(75)).toBe('1:15')
    expect(formatDuration(3725)).toBe('1:02:05')
  })
})

describe('site renderer', () => {
  it('runs the page in a scripts-only sandbox and lists the quoted passages', () => {
    const page = '<!DOCTYPE html><html><head></head><body><p>Hello</p></body></html>'
    const { container } = renderView(
      artifact({ renderer: 'site', output_format: 'html', content: page, meta: { passages: [passage] } })
    )
    const frame = container.querySelector('iframe')
    expect(frame).not.toBeNull()
    expect(frame?.getAttribute('sandbox')).toBe('allow-scripts')
    expect(frame?.getAttribute('srcdoc')).toBe(page)
    expect(frame?.getAttribute('referrerpolicy')).toBe('no-referrer')
    expect(frame).toHaveAttribute('title', 'outputs.renderers.siteFrameTitle')
    expect(screen.getByText('outputs.renderers.sourcesQuoted')).toBeInTheDocument()
    expect(screen.getByText('the quote')).toBeInTheDocument()
  })

  it('is the fallback for an html output with an unknown renderer', () => {
    const { container } = renderView(artifact({ renderer: 'hologram', output_format: 'html', content: '<p>x</p>' }))
    expect(container.querySelector('iframe')?.getAttribute('sandbox')).toBe('allow-scripts')
  })
})

describe('diagram renderer', () => {
  it('shows the SVG, the Excalidraw hint and the nodes', async () => {
    renderView(
      artifact({
        renderer: 'diagram',
        files: [asFile('diagram.excalidraw', 'scene', 'application/json'), asFile('diagram.svg', 'svg', 'image/svg+xml')],
        data: {
          title: 'Flow',
          nodes: [{ id: 'a', label: 'Moon', ...passage }, { id: 'b', label: 'Sea' }],
          edges: [{ from: 'a', to: 'b', label: 'pulls' }],
        },
      })
    )
    expect(await screen.findByRole('img', { name: 'Flow' })).toBeInTheDocument()
    expect(file).toHaveBeenCalledWith('generated_artifact:a', 'diagram.svg', undefined)
    expect(screen.getByText('outputs.renderers.excalidrawHint')).toBeInTheDocument()
    expect(screen.getByText('Moon → Sea')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'artifacts.sourcePassage' })).toHaveLength(1)
  })
})

describe('analysis renderer', () => {
  const analysis = (overrides: Record<string, unknown> = {}) =>
    artifact({
      renderer: 'analysis',
      files: [asFile('chart-1.png', 'chart')],
      data: {
        question: 'Which month was busiest?',
        input_name: 'visits.csv',
        code: "import pandas as pd\nprint('hi')",
        stdout: 'hi',
        table: { columns: ['Month', 'Visits'], rows: [['May', 120], ['June', 98]] },
        explanation: 'May was the **busiest** month.',
        attempts: 1,
        ...overrides,
      },
    })

  it('shows the explanation, chart, table and code', async () => {
    renderView(analysis())
    expect(screen.getByText('Which month was busiest?')).toBeInTheDocument()
    const markdown = screen.getAllByTestId('markdown').map(node => node.textContent)
    expect(markdown).toContain('May was the **busiest** month.')
    expect(markdown).toContain("```python\nimport pandas as pd\nprint('hi')\n```")
    expect(screen.getByText('outputs.renderers.analysisCode')).toBeInTheDocument()
    expect(screen.getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['Month', 'Visits'])
    expect(screen.getByRole('rowheader', { name: 'May' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: '120' })).toBeInTheDocument()
    expect(await screen.findByRole('img', { name: 'outputs.renderers.chartAlt' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows an error in an alert', () => {
    renderView(analysis({ error: 'KeyError: visits', table: null }))
    const alert = screen.getAllByRole('alert').find(node => node.textContent?.includes('KeyError'))
    expect(alert).toBeDefined()
    expect(within(alert as HTMLElement).getByText('outputs.renderers.analysisFailed')).toBeInTheDocument()
  })
})

describe('file edit renderer', () => {
  const edit = (kind: string) =>
    artifact({
      renderer: 'file_edit',
      files: [asFile('report-edited.docx', 'output', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')],
      data: {
        instruction: 'Fix the dates',
        kind,
        input_name: 'report.docx',
        summary: 'Two dates corrected.',
        changes: [
          { where: 'Paragraph 2', before: '1873', after: '1874', status: 'applied' },
          { where: 'Table 1', before: 'x', after: 'y', status: 'skipped', reason: 'text not found' },
          { where: 'Footer', before: 'a', after: 'b', status: 'mystery' },
        ],
      },
    })

  it('lists the changes, notes the original was kept, and downloads the edited file', async () => {
    const response = { data: new Blob(['x']), headers: {} }
    exportArtifact.mockResolvedValue(response)
    renderView(edit('docx'))
    expect(screen.getByText('Two dates corrected.')).toBeInTheDocument()
    expect(screen.getByText('outputs.renderers.originalUnchanged')).toBeInTheDocument()
    expect(screen.queryByText('outputs.renderers.xlsxChartsNote')).toBeNull()
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).getByText('outputs.renderers.statusApplied')).toBeInTheDocument()
    expect(within(rows[1]).getByText('outputs.renderers.statusSkipped')).toBeInTheDocument()
    expect(within(rows[1]).getByText('text not found')).toBeInTheDocument()
    expect(within(rows[2]).getByText('mystery')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'outputs.renderers.downloadEdited' }))
    await waitFor(() => expect(saveBlobResponse).toHaveBeenCalledWith(response, 'report-edited.docx'))
    expect(exportArtifact).toHaveBeenCalledWith('generated_artifact:a', 'original')
  })

  it('warns that workbook charts may not survive', () => {
    renderView(edit('xlsx'))
    expect(screen.getByText('outputs.renderers.xlsxChartsNote')).toBeInTheDocument()
  })
})
