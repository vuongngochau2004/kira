'use client'

import { PanelLeft } from 'lucide-react'
import { IconButton } from '@/components/ui/icon-button'
import { useUiStore } from '@/components/layout/ui-store'
import { useModKey } from '@/lib/use-mod-key'

/** The 44px bar on top of a view: sidebar toggle when the sidebar is out of sight, a title, actions. */
export function PageHeader({ title, actions }: { title: React.ReactNode; actions?: React.ReactNode }) {
  const mod = useModKey()
  const sidebarHidden = useUiStore((state) => state.sidebarHidden)
  const toggleSidebar = useUiStore((state) => state.toggleSidebar)
  const openMobileSidebar = useUiStore((state) => state.setMobileSidebarOpen)

  return (
    <header className="flex h-11 shrink-0 items-center gap-2 border-b px-3 md:px-4">
      <IconButton label="Mở thanh bên" className="md:hidden" onClick={() => openMobileSidebar(true)}>
        <PanelLeft aria-hidden="true" />
      </IconButton>
      {sidebarHidden && (
        <IconButton label={`Hiện thanh bên (${mod} B)`} className="hidden md:inline-flex" onClick={toggleSidebar}>
          <PanelLeft aria-hidden="true" />
        </IconButton>
      )}
      <h1 className="min-w-0 flex-1 truncate text-[13px] font-medium text-muted-foreground">{title}</h1>
      {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
    </header>
  )
}
