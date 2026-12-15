import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { DefaultModelSelectors } from './DefaultModelSelectors'
import { getTypeLabel, MODEL_TYPES } from '@/lib/providers'
import type { Model } from '@/lib/types/models'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/hooks/use-models', () => ({
  useUpdateModelDefaults: () => ({ mutate: vi.fn(), isPending: false }),
  useAutoAssignDefaults: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock('./EmbeddingModelChangeDialog', () => ({
  EmbeddingModelChangeDialog: () => null,
}))

function model(id: string, type: Model['type']): Model {
  return { id, name: id, provider: 'cohere', type, created: '', updated: '' }
}

describe('DefaultModelSelectors reranker slot', () => {
  it('shows the reranker slot with its unset hint', () => {
    render(
      <DefaultModelSelectors
        models={[model('chat', 'language'), model('embed', 'embedding'), model('rerank-v3.5', 'reranker')]}
        defaults={{ default_chat_model: 'chat', default_embedding_model: 'embed' }}
      />
    )
    expect(screen.getByText('chatFeatures.reranker.modelLabel')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.reranker.modelDesc')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.reranker.unsetHint')).toBeInTheDocument()
  })

  it('knows the reranker model type', () => {
    expect(MODEL_TYPES).toContain('reranker')
    expect(getTypeLabel('reranker')).toBe('Rerank')
  })
})

describe('DefaultModelSelectors with the outputs and chat slots together', () => {
  it('shows the image and reranker slots once each, beside the others', () => {
    render(
      <DefaultModelSelectors
        models={[
          model('chat', 'language'),
          model('embed', 'embedding'),
          model('gpt-image-1', 'image_generation'),
          model('rerank-v3.5', 'reranker'),
        ]}
        defaults={{ default_chat_model: 'chat', default_embedding_model: 'embed' }}
      />
    )
    expect(screen.getAllByText('outputs.models.defaultLabel')).toHaveLength(1)
    expect(screen.getAllByText('chatFeatures.reranker.modelLabel')).toHaveLength(1)
    expect(screen.getAllByText('outputs.models.unsetHint')).toHaveLength(1)
    expect(screen.getAllByText('chatFeatures.reranker.unsetHint')).toHaveLength(1)
  })

  it('lists every model type once', () => {
    expect(new Set(MODEL_TYPES).size).toBe(MODEL_TYPES.length)
    expect(MODEL_TYPES).toEqual(
      expect.arrayContaining(['image_generation', 'reranker'])
    )
    expect(getTypeLabel('image_generation')).toBe('Image')
  })
})
