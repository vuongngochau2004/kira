import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface UiState {
  /** Command palette (Ctrl/⌘ K) */
  paletteOpen: boolean
  /** Desktop: sidebar hidden with Ctrl/⌘ B (remembered) */
  sidebarHidden: boolean
  /** Phone: sidebar shown as a sheet */
  mobileSidebarOpen: boolean
  setPaletteOpen: (open: boolean) => void
  toggleSidebar: () => void
  setMobileSidebarOpen: (open: boolean) => void
}

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      paletteOpen: false,
      sidebarHidden: false,
      mobileSidebarOpen: false,
      setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
      toggleSidebar: () => set((state) => ({ sidebarHidden: !state.sidebarHidden })),
      setMobileSidebarOpen: (mobileSidebarOpen) => set({ mobileSidebarOpen }),
    }),
    { name: 'kira-ui', partialize: (state) => ({ sidebarHidden: state.sidebarHidden }) }
  )
)
