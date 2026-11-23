'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { BookOpen, Upload } from 'lucide-react'
import { KIRAWelcome } from '@/components/common/KiraLogo'
import { ChatInput } from '@/features/chat/components/ChatInput'
import { MessageRow } from '@/features/chat/components/MessageRow'
import { conversationSources } from '@/features/chat/conversation-sources'
import { useChatScroll } from '@/features/chat/hooks/use-chat-scroll'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import type { ChatSource, Message } from '@/features/chat/types'
import { cn } from '@/lib/utils'

export type { Message } from '@/features/chat/types'

const WELCOME_FADE_MS = 300
const COPIED_FEEDBACK_MS = 1600

interface ChatViewProps {
  messages: Message[]
  isLoading: boolean
  onSendMessage: (content: string) => void
  onStopGenerating?: () => void
  onClearChat: () => void
  error?: string | null
  className?: string
  activeConversationId?: string | null
  isNewChat?: boolean
  /** The first message is waiting for its conversation to be created */
  isOptimistic?: boolean
  retryMessage?: () => void
  isRetryable?: boolean
}

/** Welcome screen that fades out once the first message of a new chat appears. */
function useWelcome(isNewChat: boolean, messages: Message[]) {
  const [visible, setVisible] = useState(isNewChat)
  const [exiting, setExiting] = useState(false)

  useEffect(() => {
    setVisible(isNewChat)
    setExiting(false)
  }, [isNewChat])

  useEffect(() => {
    const started = messages.length > 0 && (!isNewChat || messages.some((message) => message.isOptimistic))
    if (!started || !visible) return
    setExiting(true)
    const timer = setTimeout(() => {
      setVisible(false)
      setExiting(false)
    }, WELCOME_FADE_MS)
    return () => clearTimeout(timer)
  }, [messages, visible, isNewChat])

  return { visible, exiting }
}

export function ChatView({
  messages,
  isLoading,
  onSendMessage,
  onStopGenerating,
  onClearChat,
  error,
  className,
  activeConversationId = null,
  isNewChat = true,
  isOptimistic = false,
  retryMessage,
  isRetryable = false,
}: ChatViewProps) {
  const sourceCount = useSourcesStore((state) => state.sources.length)
  const isSourcesOpen = useSourcesStore((state) => state.isOpen)
  const setActiveSourceId = useSourcesStore((state) => state.setActiveSourceId)
  const setSources = useSourcesStore((state) => state.setSources)
  const setSourcesOpen = useSourcesStore((state) => state.setIsOpen)
  const replaceSourcesForConversation = useSourcesStore((state) => state.replaceForConversation)
  const resetSources = useSourcesStore((state) => state.reset)
  const [input, setInput] = useState('')
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const messagesContainerRef = useRef<HTMLDivElement>(null)
  const welcome = useWelcome(isNewChat, messages)
  const savedSources = useMemo(() => conversationSources(messages), [messages])

  useChatScroll(messagesContainerRef, messages, { isLoading, isOptimistic, welcomeVisible: welcome.visible })

  // The source panel lists every source of the conversation's saved answers.
  useEffect(() => {
    if (isNewChat || !activeConversationId) {
      resetSources()
      return
    }
    replaceSourcesForConversation(activeConversationId, savedSources)
  }, [activeConversationId, savedSources, isNewChat, replaceSourcesForConversation, resetSources])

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

  return (
    <div className={cn('flex h-full min-h-0 flex-col bg-background', className)}>
      <header className="flex h-14 shrink-0 items-center justify-between border-b px-4 md:px-6">
        <h1 className="truncate text-sm font-semibold">{isNewChat ? 'Cuộc trò chuyện mới' : 'Cuộc trò chuyện'}</h1>
        <div className="flex items-center gap-2">
          <Link href="/uploads" className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary">
            <Upload className="h-4 w-4" aria-hidden="true" />Tài liệu
          </Link>
          <button
            id="conversation-sources-trigger"
            type="button"
            onClick={() => setSourcesOpen(!isSourcesOpen)}
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary"
            aria-expanded={isSourcesOpen}
            aria-label={`${isSourcesOpen ? 'Đóng' : 'Mở'} nguồn trích dẫn, ${sourceCount} nguồn`}
          >
            <BookOpen className="h-4 w-4" aria-hidden="true" />Nguồn ({sourceCount})
          </button>
        </div>
      </header>

      <div ref={messagesContainerRef} role="log" aria-label="Tin nhắn" aria-live="polite" className="min-h-0 flex-1 scroll-smooth overflow-y-auto">
        <div className="mx-auto max-w-3xl px-4 py-6">
          {welcome.visible ? (
            <div className={cn('transition-opacity duration-300 ease-in-out', welcome.exiting ? 'opacity-0' : 'opacity-100')}>
              <KIRAWelcome className="min-h-full" variant="gradient" />
            </div>
          ) : (
            <>
              {messages.map((message, index) => (
                <MessageRow
                  key={message.id}
                  message={message}
                  isLoading={isLoading && index === messages.length - 1}
                  copied={copiedMessageId === message.id}
                  onCitationClick={(citation, source) => openCitation(citation, source, message.sources)}
                  onCopy={copyMessage}
                  onEdit={editMessage}
                />
              ))}
              {/* Room below a new question so it can sit at the top while its answer streams */}
              <div
                aria-hidden="true"
                className="shrink-0 transition-[height] duration-200"
                style={{ height: isLoading || isOptimistic ? 'calc(100dvh - 220px)' : 0 }}
              />
            </>
          )}
        </div>
      </div>

      {error && (
        <div className="mx-auto max-w-3xl px-4 pb-2">
          <div role="alert" className="flex items-center justify-between rounded-xl bg-destructive/10 px-4 py-3 text-sm text-destructive">
            <span>{error}</span>
            <div className="flex gap-2">
              {isRetryable && retryMessage && (
                <button onClick={retryMessage} className="text-xs underline">Thử lại</button>
              )}
              <button onClick={() => window.location.reload()} className="text-xs underline">Tải lại</button>
            </div>
          </div>
        </div>
      )}

      <ChatInput
        ref={textareaRef}
        value={input}
        onChange={setInput}
        onSubmit={submit}
        isLoading={isLoading}
        onStop={onStopGenerating}
        onNewChat={messages.length > 0 ? onClearChat : undefined}
      />
    </div>
  )
}
