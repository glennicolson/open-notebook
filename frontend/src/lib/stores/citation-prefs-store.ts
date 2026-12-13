import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface CitationPrefsState {
  /** Underline statements the verifier could not support, and uncited ones. */
  underlineFlagged: boolean
  setUnderlineFlagged: (value: boolean) => void
}

export const useCitationPrefsStore = create<CitationPrefsState>()(
  persist(
    (set) => ({
      underlineFlagged: false,
      setUnderlineFlagged: (value) => set({ underlineFlagged: value }),
    }),
    { name: 'citation-prefs-storage' }
  )
)
