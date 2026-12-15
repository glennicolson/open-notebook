import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { ArtifactType, OutputCapabilities } from '@/lib/types/artifacts'
import { GenerateArtifactDialog } from './GenerateArtifactDialog'

const generate = vi.fn()
const generateFromUpload = vi.fn()
let capabilities: OutputCapabilities | undefined

vi.mock('@/lib/hooks/use-artifacts', () => ({
  useGenerateArtifact: () => ({ mutate: generate, isPending: false }),
  useGenerateFromUpload: () => ({ mutate: generateFromUpload, isPending: false }),
  useOutputCapabilities: () => ({ data: capabilities }),
  useOutputSettings: () => ({ data: { sandbox_enabled: false, image_size: '1536x1024', image_quality: 'medium' } }),
}))
vi.mock('@/components/common/ModelSelector', () => ({
  ModelSelector: ({ label }: { label: string }) => <div data-testid="tts-model">{label}</div>,
}))

const sources = [
  { id: 'source:a', title: 'Harbour data' },
  { id: 'source:b', title: 'Survey form' },
]

const typeFor = (renderer: string): ArtifactType => ({
  id: `artifact_type:${renderer}`, name: renderer, title: renderer, description: '', prompt: '',
  output_format: 'json', renderer, builtin: true, created: '', updated: '',
})

const renderDialog = (renderer: string) =>
  render(<GenerateArtifactDialog type={typeFor(renderer)} notebookId="notebook:n" sources={sources} onClose={vi.fn()} />)

const generateButton = () => screen.getByRole('button', { name: 'artifacts.generate' })

describe('GenerateArtifactDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    capabilities = { image_model: true, tts_model: true, sandbox_enabled: true, video_renderer: true }
  })

  it('offers image size and quality for a comic, with the saved defaults', () => {
    renderDialog('comic')
    expect(screen.getByLabelText('outputs.generate.imageSize')).toHaveTextContent('outputs.generate.sizeLandscape')
    expect(screen.getByLabelText('outputs.generate.imageQuality')).toHaveTextContent('outputs.generate.qualityMedium')
    expect(screen.queryByText('outputs.generate.illustrate')).toBeNull()

    fireEvent.click(generateButton())
    expect(generate.mock.calls[0][0]).toMatchObject({
      type_id: 'artifact_type:comic',
      source_ids: ['source:a', 'source:b'],
      options: { image_size: '1536x1024', image_quality: 'medium' },
    })
  })

  it('will not make a comic without an image model', () => {
    capabilities = { image_model: false, tts_model: true, sandbox_enabled: true, video_renderer: true }
    renderDialog('comic')
    expect(screen.getByText('outputs.generate.noImageModelComic')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'outputs.generate.openModels' })).toHaveAttribute('href', '/settings/models')
    expect(generateButton()).toBeDisabled()
  })

  it('offers an illustration switch and image options for an infographic', () => {
    renderDialog('infographic')
    expect(screen.getByText('outputs.generate.illustrate')).toBeInTheDocument()
    expect(screen.getByLabelText('outputs.generate.imageSize')).toBeInTheDocument()
  })

  it('notes that an infographic is made without an illustration when there is no image model', () => {
    capabilities = { image_model: false, tts_model: true, sandbox_enabled: true, video_renderer: true }
    renderDialog('infographic')
    expect(screen.getByText('outputs.generate.noImageModelInfographic')).toBeInTheDocument()
    expect(generateButton()).toBeEnabled()
    fireEvent.click(generateButton())
    expect(generate.mock.calls[0][0].options).toEqual({ illustrate: false })
  })

  it('offers format, voice and a text-to-speech model for a video', () => {
    renderDialog('video')
    expect(screen.getByLabelText('outputs.generate.videoFormat')).toHaveTextContent('outputs.generate.formatExplainer')
    expect(screen.getByTestId('tts-model')).toHaveTextContent('outputs.generate.ttsModel')
    fireEvent.change(screen.getByLabelText('outputs.generate.voice'), { target: { value: ' nova ' } })
    fireEvent.click(generateButton())
    expect(generate.mock.calls[0][0].options).toEqual({ format: 'explainer', voice: 'nova' })
  })

  it('will not make a video without a text-to-speech model', () => {
    capabilities = { image_model: true, tts_model: false, sandbox_enabled: true, video_renderer: true }
    renderDialog('video')
    expect(screen.getByText('outputs.generate.noTtsModel')).toBeInTheDocument()
    expect(generateButton()).toBeDisabled()
  })

  it('needs a file and a question for a data analysis, and uploads the file', () => {
    renderDialog('analysis')
    // No source checklist: the input is one file.
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
    expect(screen.getByText('outputs.generate.questionLabel')).toBeInTheDocument()
    expect(generateButton()).toBeDisabled()

    fireEvent.click(screen.getByRole('radio', { name: 'outputs.generate.inputUpload' }))
    const input = screen.getByLabelText('outputs.generate.inputLabel')
    expect(input).toHaveAttribute('accept', '.csv,.tsv,.txt,.xlsx')

    fireEvent.change(input, { target: { files: [new File(['a,b'], 'notes.docx')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('outputs.generate.fileWrongType')

    const file = new File(['month,sales\n1,2'], 'sales.csv', { type: 'text/csv' })
    fireEvent.change(input, { target: { files: [file] } })
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Which month sold most?' } })
    expect(generateButton()).toBeEnabled()
    fireEvent.click(generateButton())

    expect(generate).not.toHaveBeenCalled()
    expect(generateFromUpload.mock.calls[0][0]).toEqual({
      notebook_id: 'notebook:n',
      type_id: 'artifact_type:analysis',
      instructions: 'Which month sold most?',
      file,
    })
  })

  it('will not run a data analysis while the sandbox is off', () => {
    capabilities = { image_model: true, tts_model: true, sandbox_enabled: false, video_renderer: true }
    renderDialog('analysis')
    expect(screen.getByText('outputs.generate.sandboxOff')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'outputs.generate.openSettings' })).toHaveAttribute(
      'href',
      '/settings#studio-outputs'
    )
    expect(generateButton()).toBeDisabled()
  })

  it('says a file edit never changes the original', () => {
    renderDialog('file_edit')
    expect(screen.getByText('outputs.generate.fileEditNote')).toBeInTheDocument()
    expect(screen.getByText('outputs.generate.changeLabel')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'outputs.generate.inputUpload' }))
    expect(screen.getByLabelText('outputs.generate.inputLabel')).toHaveAttribute('accept', '.docx,.xlsx,.pdf')
  })

  it('keeps other types as they were: no options', () => {
    renderDialog('markdown')
    expect(screen.queryByText('outputs.generate.options')).toBeNull()
    fireEvent.click(generateButton())
    expect(generate.mock.calls[0][0]).toEqual({
      notebook_id: 'notebook:n',
      type_id: 'artifact_type:markdown',
      source_ids: ['source:a', 'source:b'],
      instructions: undefined,
    })
  })
})
