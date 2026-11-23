'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { PanelRight } from 'lucide-react'
import { PageHeader } from '@/components/layout/PageHeader'
import { IconButton } from '@/components/ui/icon-button'
import { ChatInput } from '@/features/chat/components/ChatInput'
import { MessageRow } from '@/features/chat/components/MessageRow'
import { UNTITLED } from '@/features/chat/components/RecentConversations'
import { latestAnswerSources } from '@/features/chat/conversation-sources'
import { useChatScroll } from '@/features/chat/hooks/use-chat-scroll'
import { useConversations } from '@/features/chat/hooks/use-conversations'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import type { ChatSource, Message } from '@/features/chat/types'
import { useDocumentList } from '@/features/documents/hooks/use-document-list'
import { useModKey } from '@/lib/use-mod-key'

const COPIED_FEEDBACK_MS = 1600

interface ChatViewProps {
  messages: Message[]
  isLoading: boolean
  onSendMessage: (content: string) => void
  onStopGenerating?: () => void
  error?: string | null
  activeConversationId?: string | null
  isNewChat?: boolean
  /** The first message is waiting for its conversation to be created */
  isOptimistic?: boolean
  retryMessage?: () => void
  isRetryable?: boolean
}

function EmptyChat({ children }: { children: React.ReactNode }) {
  const { data: documents } = useDocumentList()
  const ready = documents?.filter((doc) => doc.status === 'completed').length ?? 0
  return (
    <div className="flex flex-1 flex-col items-center justify-center px-4 pb-[14vh]">
      <div className="w-full max-w-[680px] space-y-5">
        <div className="space-y-1.5">
          <h2 className="text-[22px] font-semibold tracking-tight">Hỏi về tài liệu của bạn</h2>
          <p className="text-[13px] text-muted-foreground">
            {ready > 0 ? (
              <>Trả lời từ {ready} tài liệu đã lập chỉ mục, mỗi ý kèm trích dẫn tới đúng trang.</>
            ) : (
              <>Chưa có tài liệu nào sẵn sàng. <Link href="/documents" className="text-foreground underline underline-offset-2">Tải tài liệu lên</Link> để bắt đầu.</>
            )}
          </p>
        </div>
        {children}
      </div>
    </div>
  )
}

export function ChatView({
  messages,
  isLoading,
  onSendMessage,
  onStopGenerating,
  error,
  activeConversationId = null,
  isNewChat = true,
  isOptimistic = false,
  retryMessage,
  isRetryable = false,
}: ChatViewProps) {
  const mod = useModKey()
  const sourceCount = useSourcesStore((state) => state.sources.length)
  const isSourcesOpen = useSourcesStore((state) => state.isOpen)
  const setActiveSourceId = useSourcesStore((state) => state.setActiveSourceId)
  const setSources = useSourcesStore((state) => state.setSources)
  const setSourcesOpen = useSourcesStore((state) => state.setIsOpen)
  const replaceSourcesForConversation = useSourcesStore((state) => state.replaceForConversation)
  const resetSources = useSourcesStore((state) => state.reset)
  const { data: conversations } = useConversations()
  const [input, setInput] = useState('')
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const messagesContainerRef = useRef<HTMLDivElement>(null)
  const latestSources = useMemo(() => latestAnswerSources(messages), [messages])
  const empty = messages.length === 0
  const title = isNewChat
    ? UNTITLED
    : conversations?.find((conversation) => conversation.id === activeConversationId)?.title || UNTITLED

  useChatScroll(messagesContainerRef, messages, { isLoading, isOptimistic, welcomeVisible: empty })

  // The panel shows the sources of the latest saved answer until a citation of another answer is clicked.
  useEffect(() => {
    if (isNewChat || !activeConversationId) {
      resetSources()
      return
    }
    replaceSourcesForConversation(activeConversationId, latestSources)
  }, [activeConversationId, latestSources, isNewChat, replaceSourcesForConversation, resetSources])

  const focusInput = useCallback((caretAtEnd = false) => {
    requestAnimationFrame(() => {
      const textarea = textareaRef.current
      textarea?.focus()
      if (caretAtEnd && textarea) textarea.setSelectionRange(textarea.value.length, textarea.value.length)
    })
  }, [])

  const submit = useCallback(() => {
    if (!input.trim() || isLoading) return
    onSendMessage(input.trim())
    setInput('')
    focusInput()
  }, [focusInput, input, isLoading, onSendMessage])

  const copyMessage = useCallback(async (message: Message) => {
    try {
      await navigator.clipboard.writeText(message.content || '')
      setCopiedMessageId(message.id)
      window.setTimeout(() => {
        setCopiedMessageId((current) => (current === message.id ? null : current))
      }, COPIED_FEEDBACK_MS)
    } catch (err) {
      console.error('Failed to copy message:', err)
    }
  }, [])

  const editMessage = useCallback((message: Message) => {
    setInput(message.content || '')
    focusInput(true)
  }, [focusInput])

  /** Open the source panel on the clicked citation, listing the sources of that answer. */
  const openCitation = useCallback((index: number, source: ChatSource, answerSources?: ChatSource[]) => {
    setSources(answerSources || [source])
    setActiveSourceId(source.chunk_id || source.id || `source-${index}`)
    setSourcesOpen(true)
  }, [setActiveSourceId, setSources, setSourcesOpen])

  const composer = (
    <ChatInput
      ref={textareaRef}
      value={input}
      onChange={setInput}
      onSubmit={submit}
      isLoading={isLoading}
      onStop={onStopGenerating}
      autoFocus={empty}
      placeholder={empty ? 'Ví dụ: Thủ tục cấp bản sao văn bằng mất bao lâu?' : 'Hỏi tiếp về tài liệu…'}
    />
  )

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title={title}
        actions={
          <IconButton
            id="conversation-sources-trigger"
            label={`${isSourcesOpen ? 'Đóng' : 'Mở'} panel nguồn, ${sourceCount} nguồn (${mod} .)`}
            aria-expanded={isSourcesOpen}
            active={isSourcesOpen}
            onClick={() => setSourcesOpen(!isSourcesOpen)}
            className="w-auto gap-1.5 px-2"
          >
            <PanelRight aria-hidden="true" />
            {sourceCount > 0 && <span className="font-mono text-[11px]">{sourceCount}</span>}
          </IconButton>
        }
      />

      {empty ? (
        <EmptyChat>{composer}</EmptyChat>
      ) : (
        <>
          <div ref={messagesContainerRef} role="log" aria-label="Tin nhắn" aria-live="polite" className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto flex max-w-[720px] flex-col gap-7 px-4 py-8 md:px-6">
              {messages.map((message, index) => (
                <MessageRow
                  key={message.id}
                  message={message}
                  isLoading={isLoading && index === messages.length - 1}
                  answerPending={(isLoading || isOptimistic) && index >= messages.length - 2}
                  copied={copiedMessageId === message.id}
                  onCitationClick={(citation, source) => openCitation(citation, source, message.sources)}
                  onCopy={copyMessage}
                  onEdit={editMessage}
                />
              ))}
              {/* Room below a new question so it can sit at the top while its answer streams */}
              <div aria-hidden="true" className="shrink-0" style={{ height: isLoading || isOptimistic ? 'calc(100dvh - 260px)' : 0 }} />
            </div>
          </div>

          {error && (
            <div className="mx-auto w-full max-w-[720px] px-4 pb-2 md:px-6">
              <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-destructive/30 px-3 py-2 text-[13px] text-destructive">
                <span>{error}</span>
                {isRetryable && retryMessage && (
                  <button type="button" onClick={retryMessage} className="shrink-0 font-medium underline underline-offset-2">Thử lại</button>
                )}
              </div>
            </div>
          )}

          <div className="mx-auto w-full max-w-[720px] px-4 pb-5 md:px-6">{composer}</div>
        </>
      )}
    </div>
  )
}
