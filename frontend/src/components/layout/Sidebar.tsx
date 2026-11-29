'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { MessageSquare, Scale, Search, SquarePen } from 'lucide-react'
import { LogoMark } from '@/components/common/LogoMark'
import { IconButton } from '@/components/ui/icon-button'
import { Kbd } from '@/components/ui/kbd'
import { UserMenu } from '@/components/layout/UserMenu'
import { useUiStore } from '@/components/layout/ui-store'
import { useNewChat } from '@/components/layout/use-new-chat'
import { useAuthStore } from '@/features/auth/store'
import { RecentConversations } from '@/features/chat/components/RecentConversations'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useModKey } from '@/lib/use-mod-key'
import { cn } from '@/lib/utils'

function NavLink({ href, active, icon, label, onNavigate }: {
  href: string
  active: boolean
  icon: React.ReactNode
  label: string
  onNavigate?: () => void
}) {
  return (
    <Link
      href={href}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] outline-none focus-visible:bg-accent [&_svg]:size-[15px]',
        active ? 'bg-accent text-foreground' : 'text-muted-foreground hover:bg-accent/60 hover:text-foreground'
      )}
    >
      {icon}
      <span className="flex-1">{label}</span>
    </Link>
  )
}

/** Navigation: new chat, search, the chat view, the legal corpus for admins, recent conversations and the account. */
export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname()
  const mod = useModKey()
  const newChat = useNewChat()
  const openPalette = useUiStore((state) => state.setPaletteOpen)
  const activeConversationId = useConversationStore((state) => state.activeConversationId)
  const isAdmin = useAuthStore((state) => state.user?.role === 'admin')

  return (
    <nav aria-label="Thanh bên" className="flex h-full w-full flex-col gap-0.5 bg-sidebar px-2 py-2.5">
      <div className="flex items-center justify-between pb-2.5 pl-1.5 pr-0.5">
        <span className="flex items-center gap-2">
          <LogoMark />
          <span className="text-[13px] font-semibold tracking-wide">KIRA</span>
        </span>
        <IconButton
          label={`Cuộc trò chuyện mới (${mod} Shift O)`}
          onClick={() => {
            newChat()
            onNavigate?.()
          }}
        >
          <SquarePen aria-hidden="true" />
        </IconButton>
      </div>

      <button
        type="button"
        onClick={() => {
          onNavigate?.()
          openPalette(true)
        }}
        className="mb-2 flex h-8 items-center justify-between rounded-lg border bg-card px-2.5 text-[13px] text-muted-foreground outline-none hover:text-foreground focus-visible:border-ring"
      >
        <span className="flex items-center gap-2">
          <Search className="size-3.5" aria-hidden="true" />
          Tìm kiếm
        </span>
        <Kbd>{mod} K</Kbd>
      </button>

      <NavLink
        href={activeConversationId ? `/conversation?id=${activeConversationId}` : '/conversation'}
        active={pathname.startsWith('/conversation')}
        icon={<MessageSquare aria-hidden="true" />}
        label="Trò chuyện"
        onNavigate={onNavigate}
      />
      {isAdmin && (
        <NavLink
          href="/admin/legal"
          active={pathname.startsWith('/admin/legal')}
          icon={<Scale aria-hidden="true" />}
          label="Kho luật"
          onNavigate={onNavigate}
        />
      )}

      <p className="mb-1 mt-5 px-2.5 text-[11px] text-muted-foreground">Gần đây</p>
      <div className="-mx-1 min-h-0 flex-1 overflow-y-auto px-1">
        <RecentConversations
          onNavigate={onNavigate}
          onDeleted={(id) => {
            if (id === activeConversationId) newChat()
          }}
        />
      </div>

      <div className="pt-2">
        <UserMenu />
      </div>
    </nav>
  )
}
