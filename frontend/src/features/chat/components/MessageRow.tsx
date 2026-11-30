'use client'

import { memo } from 'react'
import { Check, Copy, Pencil } from 'lucide-react'
import { IconButton } from '@/components/ui/icon-button'
import type { AnswerPart } from '@/features/chat/answer-parts'
import { ActionPreview } from '@/features/chat/components/ActionPreview'
import { DiagramPreview } from '@/features/chat/components/DiagramPreview'
import { MessageAttachments } from '@/features/chat/components/MessageAttachments'
import { StreamingText } from '@/features/chat/components/StreamingText'
import { TurnSteps } from '@/features/chat/components/TurnSteps'
import { LEGAL_DISCLAIMER } from '@/features/chat/legal-citation'
import type { ChatSource, DiagramParent, Message } from '@/features/chat/types'
import { cn } from '@/lib/utils'

function streamLabel(message: Message): string | null {
  if (message.streamingState === 'stopped') return 'Đã dừng. Bản nháp chưa được lưu.'
  if (!message.isStreaming) return null
  // A running step already says what is happening.
  if (message.steps?.some((step) => step.state === 'running')) return null
  if (message.streamingState === 'tool') return message.toolLabel || 'Đang xử lý yêu cầu…'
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
  onSelectDiagram?: (parent: DiagramParent, title: string) => void
}

const partNames = new Map([['documents', 'Pháp luật'], ['weather', 'Thời tiết'], ['agent', 'Trả lời']])
const outcomeLabels = {
  missing: 'Thiếu dữ liệu',
  clarification: 'Cần làm rõ',
  unavailable: 'Tạm thời không khả dụng',
}

function PlainAnswer({ text }: { text: string }) {
  return <p className="whitespace-pre-wrap break-words text-[15px] leading-[1.7]">{text}</p>
}

function AnswerParts({ parts, sources, onCitationClick, messageId, conversationId, onSelectDiagram }: {
  parts: AnswerPart[]
  sources?: ChatSource[]
  onCitationClick: MessageRowProps['onCitationClick']
  messageId: string
  conversationId?: string
  onSelectDiagram?: MessageRowProps['onSelectDiagram']
}) {
  return (
    <div className="space-y-4">
      {parts.map((part, index) => (
        <div key={index} className="space-y-1">
          {parts.length > 1 && <h3 className="text-[14px] font-semibold">{partNames.get(part.plugin) ?? part.plugin}</h3>}
          {part.status !== 'success' && <p className="text-[13px] text-muted-foreground">{outcomeLabels[part.status]}</p>}
          {part.previewUnavailable && <p role="status" className="text-xs text-muted-foreground">Không thể hiển thị hình xem trước.</p>}
          {part.diagram ? (
            <DiagramPreview diagram={part.diagram} fallback={part.text} />
          ) : part.format === 'text' ? (
            <PlainAnswer text={part.text} />
          ) : (
            <StreamingText content={part.text} className="text-[15px] leading-[1.7]" sources={sources} onCitationClick={onCitationClick} />
          )}
          {part.attribution && (part.format === 'text' || !part.text.includes(part.attribution)) && (
            <p className="text-[12px] text-muted-foreground">{part.attribution}</p>
          )}
          {part.diagram && conversationId && onSelectDiagram && (
            <button
              type="button"
              className="rounded px-1 py-1 text-xs font-medium underline underline-offset-2"
              onClick={() => {
                if (part.diagram) onSelectDiagram({ message_id: messageId, version_id: part.diagram.version_id }, part.diagram.graph.title)
              }}
            >
              Sửa phiên bản này
            </button>
          )}
          {part.action && conversationId && (
            <ActionPreview key={part.action.operation_id} initial={part.action} conversationId={conversationId} messageId={messageId} />
          )}
        </div>
      ))}
    </div>
  )
}

/** A question (bordered, right) or an answer (plain text) with its hover action. */
export const MessageRow = memo(({ message, isLoading, answerPending = false, copied, onCitationClick, onCopy, onEdit, onSelectDiagram }: MessageRowProps) => {
  if (message.role === 'user') {
    return (
      <div
        data-message-id={message.id}
        data-message-role="user"
        className={cn('group/message flex flex-col items-end gap-1', message.isOptimistic && 'opacity-70')}
      >
        {message.attachments && <MessageAttachments attachments={message.attachments} />}
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-[20px] bg-muted px-4 py-3 text-[15px] leading-relaxed">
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
      {message.steps && <TurnSteps key={message.isStreaming ? 'live' : 'done'} steps={message.steps} live={Boolean(message.isStreaming)} />}
      {label && (
        <div role="status" aria-live="polite" className="flex items-center gap-2 text-[13px] text-muted-foreground">
          {message.isStreaming && <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-foreground" />}
          {label}
        </div>
      )}
      {message.parts ? (
        <AnswerParts parts={message.parts} sources={message.sources} onCitationClick={onCitationClick} conversationId={message.savedConversationId} messageId={message.id} onSelectDiagram={onSelectDiagram} />
      ) : message.streamingState === 'stopped' ? (
        <PlainAnswer text={message.content || ''} />
      ) : (message.content || !message.isStreaming) && (
        <StreamingText
          content={message.content || ''}
          isStreaming={streaming}
          className="text-[15px] leading-[1.7]"
          sources={message.sources}
          onCitationClick={onCitationClick}
        />
      )}
      {!message.isStreaming && message.sources?.some((source) => source.legal) && (
        <p className="text-[12px] text-muted-foreground">{LEGAL_DISCLAIMER}</p>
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
