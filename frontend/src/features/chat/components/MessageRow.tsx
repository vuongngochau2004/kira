'use client'

import { memo } from 'react'
import { Check, Copy, Pencil } from 'lucide-react'
import { SourceCitation } from '@/features/chat/components/SourceCitation'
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

function UserMessage({ content, unsaved }: { content: string; unsaved?: boolean }) {
  return (
    <>
      <div className="rounded-3xl bg-muted/60 px-5 py-3 text-foreground">
        <p className="whitespace-pre-wrap break-words leading-relaxed">{content}</p>
      </div>
      {unsaved && (
        <span className="mt-1 px-2 text-xs text-muted-foreground" aria-label="Tin nhắn chưa lưu">
          Chưa lưu
        </span>
      )}
    </>
  )
}

function AssistantMessage({ message, isStreaming, onCitationClick }: {
  message: Message
  isStreaming: boolean
  onCitationClick: (index: number, source: ChatSource) => void
}) {
  const label = streamLabel(message)
  return (
    <div className="py-2 text-base text-foreground">
      {label && (
        <div role="status" aria-live="polite" className="mb-2 text-xs font-medium text-muted-foreground">
          {label}
        </div>
      )}
      <StreamingText
        content={message.content || ''}
        isStreaming={isStreaming}
        className="text-[15px] leading-relaxed md:text-base"
        sources={message.sources}
        onCitationClick={onCitationClick}
      />
    </div>
  )
}

const ACTION = 'inline-flex h-7 items-center gap-1 rounded-md px-2 text-xs transition-colors hover:bg-muted hover:text-foreground'

interface MessageRowProps {
  message: Message
  /** The conversation is waiting for this (last) message's answer */
  isLoading: boolean
  copied: boolean
  onCitationClick: (index: number, source: ChatSource) => void
  onCopy: (message: Message) => void
  onEdit: (message: Message) => void
}

/** One message with its citations summary and copy / edit actions. */
export const MessageRow = memo(({ message, isLoading, copied, onCitationClick, onCopy, onEdit }: MessageRowProps) => {
  const isUser = message.role === 'user'
  const sources = message.sources ?? []
  return (
    <div
      data-message-id={message.id}
      data-message-role={message.role}
      className={cn('group/message mb-6 flex gap-3', isUser ? 'justify-end' : 'justify-start', message.isOptimistic && 'opacity-70')}
    >
      <div className={cn('flex max-w-[85%] flex-col', isUser ? 'items-end' : 'w-full max-w-full')}>
        {isUser ? (
          <UserMessage content={message.content} unsaved={message.unsaved} />
        ) : (
          <AssistantMessage message={message} isStreaming={message.isStreaming ?? isLoading} onCitationClick={onCitationClick} />
        )}

        {!isUser && !message.isStreaming && sources.length > 0 && (
          <div className="mt-2">
            <SourceCitation sources={sources} onClick={() => onCitationClick(0, sources[0])} />
          </div>
        )}

        <div
          className={cn(
            'mt-2 flex items-center gap-1 text-muted-foreground opacity-0 transition-opacity duration-150 focus-within:opacity-100 group-hover/message:opacity-100',
            isUser ? 'justify-end' : 'justify-start'
          )}
        >
          <button type="button" onClick={() => onCopy(message)} className={ACTION} aria-label="Sao chép tin nhắn" title="Sao chép">
            {copied ? <Check className="h-3.5 w-3.5 text-primary" /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? 'Đã copy' : 'Copy'}</span>
          </button>
          <button type="button" onClick={() => onEdit(message)} className={ACTION} aria-label="Sửa tin nhắn" title="Sửa">
            <Pencil className="h-3.5 w-3.5" />
            <span>Sửa</span>
          </button>
        </div>
      </div>
    </div>
  )
})
MessageRow.displayName = 'MessageRow'
