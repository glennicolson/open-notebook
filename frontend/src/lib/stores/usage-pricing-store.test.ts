import { describe, it, expect, beforeEach } from 'vitest'
import { useUsagePricingStore } from './usage-pricing-store'

describe('usage pricing store', () => {
  beforeEach(() => {
    localStorage.clear()
    useUsagePricingStore.setState({ prices: {} })
  })

  it('stores a price per model and field', () => {
    const { setPrice } = useUsagePricingStore.getState()
    setPrice('openai/gpt-x', 'input', 2.5)
    setPrice('openai/gpt-x', 'output', 10)
    expect(useUsagePricingStore.getState().prices).toEqual({
      'openai/gpt-x': { input: 2.5, output: 10 },
    })
  })

  it('removes a cleared field, then the model once it has no price left', () => {
    const { setPrice } = useUsagePricingStore.getState()
    setPrice('openai/gpt-x', 'input', 2.5)
    setPrice('openai/gpt-x', 'output', 10)
    setPrice('openai/gpt-x', 'input', undefined)
    expect(useUsagePricingStore.getState().prices).toEqual({ 'openai/gpt-x': { output: 10 } })
    setPrice('openai/gpt-x', 'output', undefined)
    expect(useUsagePricingStore.getState().prices).toEqual({})
  })

  it('persists only the prices, under its own key', () => {
    useUsagePricingStore.getState().setPrice('ollama/llama3', 'input', 0)
    const stored = JSON.parse(localStorage.getItem('usage-pricing-storage') ?? '{}')
    expect(stored.state).toEqual({ prices: { 'ollama/llama3': { input: 0 } } })
  })
})
