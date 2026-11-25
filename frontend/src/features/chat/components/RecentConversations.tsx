'use client'

import { useState } from 'react'
import Link from 'next/link'
import { MoreHorizontal, Trash2 } from 'lucide-react'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { Conversation } from '@/features/chat/api'
import { useConversations, useDeleteConversation } from '@/features/chat/hooks/use-conversations'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { cn } from '@/lib/utils'

export const UNTITLED = 'Cuộc trò chuyện mới'

/** Sidebar history: each conversation links to itself; ⋯ deletes it. */
export function RecentConversations({ onNavigate, onDeleted }: { onNavigate?: () => void; onDeleted?: (id: string) => void }) {
  const { data: conversations = [], isLoading } = useConversations()
  const activeId = useConversationStore((state) => state.activeConversationId)
  const remove = useDeleteConversation()
  const [target, setTarget] = useState<Conversation | null>(null)

  if (isLoading) return null
  if (conversations.length === 0) {
    return <p className="px-2.5 py-1 text-[12px] text-muted-foreground">Chưa có cuộc trò chuyện nào.</p>
  }

  return (
    <>
      <ul className="flex flex-col gap-px">
        {conversations.map((conversation) => {
          const active = conversation.id === activeId
          return (
            <li key={conversation.id} className="group/item relative">
              <Link
                href={`/conversation?id=${conversation.id}`}
                onClick={onNavigate}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'block truncate rounded-md py-1.5 pl-2.5 pr-8 text-[13px] outline-none focus-visible:bg-accent',
                  active ? 'bg-accent text-foreground' : 'text-muted-foreground hover:bg-accent/60 hover:text-foreground'
                )}
              >
                {conversation.title || UNTITLED}
              </Link>
              <DropdownMenu>
                <DropdownMenuTrigger
                  aria-label={`Thao tác với ${conversation.title || UNTITLED}`}
                  className="absolute right-1 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded text-muted-foreground opacity-0 outline-none hover:bg-background/60 hover:text-foreground focus-visible:opacity-100 group-hover/item:opacity-100 pointer-coarse:opacity-100 data-[state=open]:opacity-100"
                >
                  <MoreHorizontal className="size-3.5" aria-hidden="true" />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  <DropdownMenuItem destructive onAction={() => setTarget(conversation)}>
                    <Trash2 aria-hidden="true" />
                    Xoá
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </li>
          )
        })}
      </ul>
      <ConfirmDialog
        open={target !== null}
        busy={remove.isPending}
        title="Xoá cuộc trò chuyện?"
        description={`“${target?.title || UNTITLED}” sẽ bị xoá cùng các câu trả lời trong đó.`}
        confirmLabel="Xoá"
        busyLabel="Đang xoá"
        confirmClassName="bg-destructive text-white hover:bg-destructive/90"
        onConfirm={() => {
          if (!target) return
          remove.mutate(target.id, {
            onSuccess: () => {
              onDeleted?.(target.id)
              setTarget(null)
            },
          })
        }}
        onDismiss={() => !remove.isPending && setTarget(null)}
      />
    </>
  )
}
