'use client'

import { memo } from 'react'
import { Check, Copy, Pencil } from 'lucide-react'
import { IconButton } from '@/components/ui/icon-button'
import { StreamingText } from '@/features/chat/components/StreamingText'
import type { ChatSource, Message } from '@/features/chat/types'
import { cn } from '@/lib/utils'

function streamLabel(message: Message): string | null {
  if (message.streamingState === 'stopped') return 'Đã dừng. Bản nháp chưa được lưu.'
  if (!message.isStreaming) return null
  if (message.streamingState === 'generating') return 'Đang soạn câu trả lời…'
  if (message.streamingState === 'retrieving') return 'Đang tìm trong tài liệu…'
  return 'Đang kết nối…'
}

interface MessageRowProps {
  message: Message
  /** The conversation is waiting for this (last) message's answer */
  isLoading: boolean
  /** A question whose answer is still in flight: not "unsaved" yet */
  answerPending?: boolean
  copied: boolean
  onCitationClick: (index: number, source: ChatSource) => void
  onCopy: (message: Message) => void
  onEdit: (message: Message) => void
}

/** A question (bordered, right) or an answer (plain text) with its hover action. */
export const MessageRow = memo(({ message, isLoading, answerPending = false, copied, onCitationClick, onCopy, onEdit }: MessageRowProps) => {
  if (message.role === 'user') {
    return (
      <div
        data-message-id={message.id}
        data-message-role="user"
        className={cn('group/message flex flex-col items-end gap-1', message.isOptimistic && 'opacity-70')}
      >
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-xl border bg-card px-3.5 py-2.5 text-[14px] leading-relaxed">
          {message.content}
        </div>
        <div className="flex h-7 items-center gap-2">
          {message.unsaved && !answerPending && <span className="text-[11px] text-muted-foreground">Chưa lưu</span>}
          <IconButton
            label="Sửa câu hỏi"
            onClick={() => onEdit(message)}
            className="opacity-0 focus-visible:opacity-100 group-hover/message:opacity-100 pointer-coarse:opacity-100"
          >
            <Pencil aria-hidden="true" />
          </IconButton>
        </div>
      </div>
    )
  }

  const label = streamLabel(message)
  const streaming = message.isStreaming ?? isLoading
  return (
    <div data-message-id={message.id} data-message-role="assistant" className="group/message flex flex-col gap-1.5">
      {label && (
        <div role="status" aria-live="polite" className="flex items-center gap-2 text-[13px] text-muted-foreground">
          {message.isStreaming && <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-foreground" />}
          {label}
        </div>
      )}
      {(message.content || !message.isStreaming) && (
        <StreamingText
          content={message.content || ''}
          isStreaming={streaming}
          className="text-[15px] leading-[1.7]"
          sources={message.sources}
          onCitationClick={onCitationClick}
        />
      )}
      {!message.isStreaming && message.content && (
        <IconButton
          label={copied ? 'Đã sao chép' : 'Sao chép câu trả lời'}
          onClick={() => onCopy(message)}
          className="-ml-1.5 opacity-0 focus-visible:opacity-100 group-hover/message:opacity-100 pointer-coarse:opacity-100"
        >
          {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
        </IconButton>
      )}
    </div>
  )
})
MessageRow.displayName = 'MessageRow'
