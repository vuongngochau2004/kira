'use client'

import { useMemo, useState } from 'react'
import { useRouter } from 'next/navigation'
import { FileText, MessageSquare, Search } from 'lucide-react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Kbd } from '@/components/ui/kbd'
import { useUiStore } from '@/components/layout/ui-store'
import { useNewChat } from '@/components/layout/use-new-chat'
import { UNTITLED } from '@/features/chat/components/RecentConversations'
import { useConversationSearch, useConversations } from '@/features/chat/hooks/use-conversations'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import { useDocumentList } from '@/features/documents/hooks/use-document-list'
import { useDocumentOpener } from '@/features/documents/hooks/use-document-opener'
import { DocumentPreviewDialog } from '@/features/documents/components/DocumentPreviewDialog'
import { useTheme } from '@/lib/theme-store'
import { useModKey } from '@/lib/use-mod-key'
import { cn } from '@/lib/utils'

interface Option {
  id: string
  group: 'Hội thoại' | 'Tài liệu' | 'Lệnh'
  label: string
  keys?: string
  icon?: React.ReactNode
  run: () => void
}

const fold = (text: string) => text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()

/** Ctrl/⌘ K: jump to a conversation or document, or run a command. */
export function CommandPalette() {
  const router = useRouter()
  const mod = useModKey()
  const open = useUiStore((state) => state.paletteOpen)
  const setOpen = useUiStore((state) => state.setPaletteOpen)
  const toggleSidebar = useUiStore((state) => state.toggleSidebar)
  const toggleSources = useSourcesStore((state) => state.toggleOpen)
  const newChat = useNewChat()
  const { setTheme } = useTheme()
  const opener = useDocumentOpener()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const { data: recent = [] } = useConversations()
  const { data: found = [] } = useConversationSearch(query)
  const { data: documents = [] } = useDocumentList()

  const options = useMemo<Option[]>(() => {
    const q = fold(query.trim())
    const conversations = (q ? found : recent.slice(0, 5)).map((conversation) => ({
      id: `c-${conversation.id}`,
      group: 'Hội thoại' as const,
      label: conversation.title || UNTITLED,
      icon: <MessageSquare aria-hidden="true" />,
      run: () => router.push(`/conversation?id=${conversation.id}`),
    }))
    const docs = q
      ? documents
          .filter((doc) => doc.status === 'completed' && fold(doc.filename).includes(q))
          .slice(0, 5)
          .map((doc) => ({
            id: `d-${doc.id}`,
            group: 'Tài liệu' as const,
            label: doc.filename,
            icon: <FileText aria-hidden="true" />,
            run: () => opener.open(doc),
          }))
      : []
    const commands: Option[] = [
      { id: 'new', group: 'Lệnh', label: 'Cuộc trò chuyện mới', keys: `${mod} Shift O`, run: newChat },
      { id: 'docs', group: 'Lệnh', label: 'Mở Tài liệu', run: () => router.push('/documents') },
      { id: 'sources', group: 'Lệnh', label: 'Bật / tắt panel nguồn', keys: `${mod} .`, run: toggleSources },
      { id: 'sidebar', group: 'Lệnh', label: 'Ẩn / hiện thanh bên', keys: `${mod} B`, run: toggleSidebar },
      { id: 'light', group: 'Lệnh', label: 'Giao diện sáng', run: () => setTheme('light') },
      { id: 'dark', group: 'Lệnh', label: 'Giao diện tối', run: () => setTheme('dark') },
      { id: 'system', group: 'Lệnh', label: 'Giao diện theo hệ thống', run: () => setTheme('system') },
    ]
    return [...conversations, ...docs, ...commands.filter((command) => !q || fold(command.label).includes(q))]
  }, [documents, found, mod, newChat, opener, query, recent, router, setTheme, toggleSidebar, toggleSources])

  const close = (next: boolean) => {
    setOpen(next)
    if (!next) {
      setQuery('')
      setActive(0)
    }
  }
  const run = (option: Option) => {
    close(false)
    option.run()
  }
  const selected = Math.min(active, Math.max(options.length - 1, 0))

  return (
    <>
      <Dialog open={open} onOpenChange={close}>
        <DialogContent
          showCloseButton={false}
          className="top-[15vh] max-w-[640px] translate-y-0 gap-0 overflow-hidden rounded-xl bg-popover p-0 shadow-2xl sm:max-w-[640px]"
        >
          <DialogTitle className="sr-only">Bảng lệnh</DialogTitle>
          <div className="flex h-12 items-center gap-2.5 border-b px-4">
            <Search className="size-4 text-muted-foreground" aria-hidden="true" />
            <input
              autoFocus
              value={query}
              onChange={(event) => {
                setQuery(event.target.value)
                setActive(0)
              }}
              onKeyDown={(event) => {
                if (event.key === 'ArrowDown') {
                  event.preventDefault()
                  setActive((selected + 1) % Math.max(options.length, 1))
                } else if (event.key === 'ArrowUp') {
                  event.preventDefault()
                  setActive((selected - 1 + options.length) % Math.max(options.length, 1))
                } else if (event.key === 'Enter' && options[selected]) {
                  event.preventDefault()
                  run(options[selected])
                }
              }}
              placeholder="Tìm hội thoại, tài liệu hoặc lệnh…"
              aria-label="Tìm hội thoại, tài liệu hoặc lệnh"
              role="combobox"
              aria-expanded="true"
              aria-controls="palette-options"
              aria-activedescendant={options[selected] ? `palette-${options[selected].id}` : undefined}
              className="h-full flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
            />
            <Kbd>Esc</Kbd>
          </div>
          <div id="palette-options" role="listbox" aria-label="Kết quả" className="max-h-[50vh] overflow-y-auto p-1.5">
            {options.length === 0 && <p className="px-3 py-6 text-center text-[13px] text-muted-foreground">Không có kết quả.</p>}
            {options.map((option, index) => (
              <div key={option.id}>
                {(index === 0 || options[index - 1].group !== option.group) && (
                  <p className="px-2.5 pb-1 pt-2 text-[11px] text-muted-foreground">{option.group}</p>
                )}
                <div
                  id={`palette-${option.id}`}
                  role="option"
                  aria-selected={index === selected}
                  onMouseMove={() => setActive(index)}
                  onClick={() => run(option)}
                  className={cn(
                    'flex cursor-default items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] [&_svg]:size-[15px] [&_svg]:text-muted-foreground',
                    index === selected && 'bg-accent'
                  )}
                >
                  <span className="flex w-4 justify-center">{option.icon}</span>
                  <span className="min-w-0 flex-1 truncate">{option.label}</span>
                  {option.keys && <span className="font-mono text-[11px] text-muted-foreground">{option.keys}</span>}
                </div>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
      <DocumentPreviewDialog {...opener.previewProps} />
    </>
  )
}
