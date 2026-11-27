'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { LogoMark } from '@/components/common/LogoMark'
import { ListChecks, PanelRight, PenLine, Lightbulb } from 'lucide-react'
import { PageHeader } from '@/components/layout/PageHeader'
import { IconButton } from '@/components/ui/icon-button'
import { ChatInput } from '@/features/chat/components/ChatInput'
import { MessageRow } from '@/features/chat/components/MessageRow'
import { UNTITLED } from '@/features/chat/components/RecentConversations'
import { latestAnswerSources } from '@/features/chat/conversation-sources'
import { useChatScroll } from '@/features/chat/hooks/use-chat-scroll'
import { useConversations } from '@/features/chat/hooks/use-conversations'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import type { Message } from '@/features/chat/types'
import { useModKey } from '@/lib/use-mod-key'

const COPIED_FEEDBACK_MS = 1600

interface ChatViewProps {
  messages: Message[]
  isLoading: boolean
  onSendMessage: (content: string, documentIds?: string[]) => void
  onStopGenerating?: () => void
  error?: string | null
  activeConversationId?: string | null
  isNewChat?: boolean
  /** The first message is waiting for its conversation to be created */
  isOptimistic?: boolean
  retryMessage?: () => void
  isRetryable?: boolean
}

const starters = [
  { icon: PenLine, label: 'Soạn thảo', draft: 'Giúp tôi soạn một email về ' },
  { icon: Lightbulb, label: 'Giải thích', draft: 'Giải thích cho tôi về ' },
  { icon: ListChecks, label: 'Lập kế hoạch', draft: 'Giúp tôi lập kế hoạch cho ' },
]

function EmptyChat({ children, onDraft }: { children: React.ReactNode; onDraft: (draft: string) => void }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-4 py-8 md:pb-[10vh]">
      <div className="mx-auto my-auto w-full max-w-[720px] space-y-6">
        <div className="flex flex-col items-center gap-4 text-center">
          <LogoMark size={42} />
          <h2 className="text-balance text-[28px] leading-tight font-semibold tracking-tight sm:text-4xl">Kira có thể giúp gì cho bạn?</h2>
        </div>
        {children}
        <div className="flex flex-wrap justify-center gap-2">
          {starters.map(({ icon: Icon, label, draft }) => (
            <button key={label} type="button" onClick={() => onDraft(draft)} className="flex min-h-11 items-center gap-2 rounded-full border px-3.5 text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
              <Icon className="size-4" aria-hidden="true" />{label}
            </button>
          ))}
        </div>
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
  const openSource = useSourcesStore((state) => state.openSource)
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

  const submit = useCallback((message: string, documentIds?: string[]) => {
    if (isLoading) return
    onSendMessage(message, documentIds)
    setInput('')
    focusInput()
  }, [focusInput, isLoading, onSendMessage])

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

  const errorBanner = error && (
    <div className="mx-auto w-full max-w-[720px] px-4 pb-2 md:px-6">
      <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-destructive/30 px-3 py-2 text-[13px] text-destructive">
        <span>{error}</span>
        {isRetryable && retryMessage && (
          <button type="button" onClick={retryMessage} className="shrink-0 font-medium underline underline-offset-2">Thử lại</button>
        )}
      </div>
    </div>
  )

  const composer = (
    <ChatInput
      ref={textareaRef}
      value={input}
      onChange={setInput}
      onSubmit={submit}
      isLoading={isLoading}
      onStop={onStopGenerating}
      autoFocus={empty}
      key={activeConversationId ?? 'new'}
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
        <EmptyChat onDraft={(draft) => { setInput(draft); focusInput(true) }}>{errorBanner}{composer}</EmptyChat>
      ) : (
        <>
          <div ref={messagesContainerRef} role="log" aria-label="Tin nhắn" aria-live="polite" className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto flex max-w-[768px] flex-col gap-7 px-4 py-8 md:px-6">
              {messages.map((message, index) => (
                <MessageRow
                  key={message.id}
                  message={message}
                  isLoading={isLoading && index === messages.length - 1}
                  answerPending={(isLoading || isOptimistic) && index >= messages.length - 2}
                  copied={copiedMessageId === message.id}
                  onCitationClick={(index, source) => openSource(message.sources ?? [source], index)}
                  onCopy={copyMessage}
                  onEdit={editMessage}
                />
              ))}
              {/* Room below a new question so it can sit at the top while its answer streams */}
              <div aria-hidden="true" className="shrink-0" style={{ height: isLoading || isOptimistic ? 'calc(100dvh - 260px)' : 0 }} />
            </div>
          </div>

          {errorBanner}

          <div className="mx-auto w-full max-w-[768px] px-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:px-6">{composer}</div>
        </>
      )}
    </div>
  )
}
