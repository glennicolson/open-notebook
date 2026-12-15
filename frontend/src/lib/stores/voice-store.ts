import { create } from 'zustand'
import { persist } from 'zustand/middleware'

/** Voice preferences kept in this browser (nothing here is private). */
interface VoicePreferencesState {
  /** Read every new answer aloud as soon as it is complete. */
  autoRead: boolean
  /** Dictation sends the message as soon as it is transcribed. */
  autoSend: boolean
  /** Last notebook chosen in Quick capture / the recorder. */
  lastNotebookId: string | null
  hasHydrated: boolean
  setAutoRead: (value: boolean) => void
  setAutoSend: (value: boolean) => void
  setLastNotebookId: (id: string | null) => void
  setHasHydrated: (value: boolean) => void
}

export const useVoiceStore = create<VoicePreferencesState>()(
  persist(
    (set) => ({
      autoRead: false,
      autoSend: false,
      lastNotebookId: null,
      hasHydrated: false,
      setAutoRead: (autoRead) => set({ autoRead }),
      setAutoSend: (autoSend) => set({ autoSend }),
      setLastNotebookId: (lastNotebookId) => set({ lastNotebookId }),
      setHasHydrated: (hasHydrated) => set({ hasHydrated }),
    }),
    {
      name: 'voice-preferences',
      partialize: (state) => ({
        autoRead: state.autoRead,
        autoSend: state.autoSend,
        lastNotebookId: state.lastNotebookId,
      }),
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true)
      },
    },
  ),
)
