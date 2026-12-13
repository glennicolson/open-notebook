import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { ModelPrice } from '@/lib/utils/usage-format'

interface UsagePricingState {
  /** Prices the user typed in, keyed by "provider/model". Never sent to the server. */
  prices: Record<string, ModelPrice>
  hasHydrated: boolean
  setHasHydrated: (state: boolean) => void
  setPrice: (key: string, field: keyof ModelPrice, value: number | undefined) => void
}

export const useUsagePricingStore = create<UsagePricingState>()(
  persist(
    (set) => ({
      prices: {},
      hasHydrated: false,
      setHasHydrated: (state) => set({ hasHydrated: state }),
      setPrice: (key, field, value) =>
        set((state) => {
          const next: ModelPrice = { ...state.prices[key], [field]: value }
          if (next.input === undefined) delete next.input
          if (next.output === undefined) delete next.output
          const prices = { ...state.prices }
          if (Object.keys(next).length === 0) {
            delete prices[key]
          } else {
            prices[key] = next
          }
          return { prices }
        }),
    }),
    {
      name: 'usage-pricing-storage',
      partialize: (state) => ({ prices: state.prices }),
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true)
      },
    },
  ),
)
