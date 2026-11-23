'use client'

import { useEffect } from 'react'

interface AppShortcuts {
  openPalette: () => void
  newChat: () => void
  toggleSidebar: () => void
  toggleSources?: () => void
}

/**
 * Ctrl/⌘ K palette · Ctrl/⌘ Shift O new chat · Ctrl/⌘ B sidebar · Ctrl/⌘ . sources.
 * (Ctrl/⌘ N and U belong to the browser and cannot be taken over.)
 */
export function useAppShortcuts({ openPalette, newChat, toggleSidebar, toggleSources }: AppShortcuts) {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.altKey) return
      const key = event.key.toLowerCase()
      const action =
        key === 'k' && !event.shiftKey ? openPalette
          : key === 'o' && event.shiftKey ? newChat
            : key === 'b' && !event.shiftKey ? toggleSidebar
              : key === '.' && !event.shiftKey ? toggleSources
                : undefined
      if (!action) return
      event.preventDefault()
      action()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [openPalette, newChat, toggleSidebar, toggleSources])
}
