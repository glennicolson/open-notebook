import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { ArtifactType } from '@/lib/types/artifacts'
import { ArtifactTypeEditorDialog, parseSchemaText } from './ArtifactTypeEditorDialog'

const save = vi.fn()
vi.mock('@/lib/hooks/use-artifacts', () => ({
  useArtifactFormats: () => ({
    data: {
      output_formats: ['markdown', 'mermaid', 'json'],
      renderers: { markdown: ['markdown'], mermaid: ['mermaid'], json: ['timeline', 'slides', 'table', 'flashcards', 'quiz', 'json'] },
    },
  }),
  useSaveArtifactType: () => ({ mutate: save, isPending: false }),
}))
vi.mock('@/components/common/ModelSelector', () => ({ ModelSelector: () => <div data-testid="model" /> }))

const timeline: ArtifactType = {
  id: 'artifact_type:timeline', name: 'timeline', title: 'Timeline', description: 'Events in order',
  prompt: 'List the dated events.', output_format: 'json', renderer: 'timeline',
  json_schema: { type: 'object', required: ['events'] }, builtin: true, created: '', updated: '',
}

describe('parseSchemaText', () => {
  it('tells empty, valid and invalid apart', () => {
    expect(parseSchemaText('  ')).toBeNull()
    expect(parseSchemaText('{"type":"object"}')).toEqual({ type: 'object' })
    expect(parseSchemaText('{oops')).toBeUndefined()
    expect(parseSchemaText('[1]')).toBeUndefined()
    expect(parseSchemaText('"text"')).toBeUndefined()
  })
})

describe('ArtifactTypeEditorDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('refuses a new type with a bad identifier or no prompt', () => {
    render(<ArtifactTypeEditorDialog open onOpenChange={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('artifacts.typeName'), { target: { value: 'Bad Name' } })
    fireEvent.change(screen.getByLabelText('artifacts.typeTitle'), { target: { value: 'Glossary' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(save).not.toHaveBeenCalled()
    expect(screen.getByLabelText('artifacts.typeName')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('artifacts.typePrompt')).toHaveAttribute('aria-invalid', 'true')
  })

  it('creates a markdown type', () => {
    const onOpenChange = vi.fn()
    save.mockImplementation((_variables, options) => options.onSuccess())
    render(<ArtifactTypeEditorDialog open onOpenChange={onOpenChange} />)
    fireEvent.change(screen.getByLabelText('artifacts.typeName'), { target: { value: 'glossary' } })
    fireEvent.change(screen.getByLabelText('artifacts.typeTitle'), { target: { value: ' Glossary ' } })
    fireEvent.change(screen.getByLabelText('artifacts.typePrompt'), { target: { value: 'Define the key terms.' } })
    // No schema field for a markdown type.
    expect(screen.queryByLabelText('artifacts.typeSchema')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(save.mock.calls[0][0]).toEqual({
      id: undefined,
      data: {
        name: 'glossary', title: 'Glossary', description: '', prompt: 'Define the key terms.',
        output_format: 'markdown', renderer: 'markdown', json_schema: null, model_id: null,
      },
    })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('edits a JSON type: the identifier is fixed and the schema must parse', () => {
    render(<ArtifactTypeEditorDialog open onOpenChange={vi.fn()} artifactType={timeline} />)
    expect(screen.getByLabelText('artifacts.typeName')).toBeDisabled()
    const schema = screen.getByLabelText('artifacts.typeSchema')
    expect((schema as HTMLTextAreaElement).value).toContain('"required"')

    fireEvent.change(schema, { target: { value: '{ not json' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(save).not.toHaveBeenCalled()
    expect(screen.getByText('artifacts.typeSchemaInvalid')).toBeInTheDocument()

    fireEvent.change(schema, { target: { value: '{"type":"object"}' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(save.mock.calls[0][0]).toMatchObject({
      id: 'artifact_type:timeline',
      data: { output_format: 'json', renderer: 'timeline', json_schema: { type: 'object' } },
    })
  })
})
