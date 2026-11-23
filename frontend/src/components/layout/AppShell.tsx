'use client'

import { usePathname } from 'next/navigation'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { CommandPalette } from '@/components/layout/CommandPalette'
import { Sidebar } from '@/components/layout/Sidebar'
import { SourcesPane } from '@/components/layout/SourcesPane'
import { useUiStore } from '@/components/layout/ui-store'
import { useAppShortcuts } from '@/components/layout/use-app-shortcuts'
import { useNewChat } from '@/components/layout/use-new-chat'
import { useSourcesStore } from '@/features/chat/stores/sources-store'

/** Sidebar · the current view · citation sources (chat only) · command palette. */
export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const inChat = pathname.startsWith('/conversation')
  const { sidebarHidden, toggleSidebar, mobileSidebarOpen, setMobileSidebarOpen, setPaletteOpen } = useUiStore()
  const toggleSources = useSourcesStore((state) => state.toggleOpen)
  const newChat = useNewChat()

  useAppShortcuts({
    openPalette: () => setPaletteOpen(true),
    newChat,
    toggleSidebar,
    toggleSources: inChat ? toggleSources : undefined,
  })

  return (
    <div className="flex h-dvh overflow-hidden bg-background text-foreground">
      {!sidebarHidden && (
        <aside className="hidden w-60 shrink-0 border-r md:flex">
          <Sidebar />
        </aside>
      )}
      <Dialog open={mobileSidebarOpen} onOpenChange={setMobileSidebarOpen}>
        <DialogContent
          className="left-0 top-0 h-dvh w-[min(280px,85vw)] max-w-none sm:max-w-none translate-x-0 translate-y-0 rounded-none border-r p-0"
          showCloseButton={false}
        >
          <DialogTitle className="sr-only">Thanh bên</DialogTitle>
          <Sidebar onNavigate={() => setMobileSidebarOpen(false)} />
        </DialogContent>
      </Dialog>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</main>
      {inChat && <SourcesPane />}
      <CommandPalette />
    </div>
  )
}
