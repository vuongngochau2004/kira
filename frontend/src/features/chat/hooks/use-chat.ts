/**
 * useChat - the messages of the active conversation and sending a question.
 *
 * A question in an existing conversation streams at once. The first question of a new chat is shown
 * immediately (dimmed), the conversation is created, then the answer streams. Stopping before the
 * answer completed leaves both messages unsaved on the server.
 */

'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { chatAPI, conversationsAPI, type ConversationMessage } from '@/features/chat/api'
import { readAnswerParts } from '@/features/chat/answer-parts'
import { CONVERSATIONS_KEY } from '@/features/chat/hooks/use-conversations'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import { createStreamingStateBuilder, ensureFlatSources, type RawCitationItem } from '@/features/chat/streaming'
import type { Message } from '@/features/chat/types'

/** Yield to the browser every few tokens so the answer paints while it streams. */
const STREAM_PAINT_INTERVAL_TOKENS = 3
const DISCONNECTED = 'Kết nối bị ngắt trước khi câu trả lời hoàn tất.'

type StateBuilder = ReturnType<typeof createStreamingStateBuilder>

function streamErrorMessage(data: unknown): string {
  if (typeof data !== 'object' || data === null) return 'Server error occurred'
  const payload = data as Record<string, unknown>
  if (typeof payload.error === 'string') return payload.error
  if (typeof payload.message === 'string') return payload.message
  return 'Server error occurred'
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error) return err.message
  if (typeof err === 'object' && err !== null && 'message' in err) return String((err as { message: unknown }).message)
  return fallback
}

function isAbortError(err: unknown): boolean {
  return typeof err === 'object' && err !== null && 'name' in err && (err as { name: unknown }).name === 'AbortError'
}

function waitForNextPaint(): Promise<void> {
  if (typeof window === 'undefined') return Promise.resolve()
  return new Promise((resolve) => window.requestAnimationFrame(() => resolve()))
}

function newTurn(content: string, optimistic: boolean): [Message, Message] {
  const now = Date.now()
  const user: Message = {
    id: `user-${now}`, role: 'user', content, timestamp: new Date(now), unsaved: true, isOptimistic: optimistic,
  }
  const assistant: Message = {
    id: `assistant-${now}`, role: 'assistant', content: '', timestamp: new Date(now),
    streamingState: 'connecting', isStreaming: true, isOptimistic: optimistic,
  }
  return [user, assistant]
}

function savedMessage(msg: ConversationMessage, conversationId: string): Message {
  const base = { id: msg.id, content: msg.content || '', timestamp: new Date(msg.created_at), isStreaming: false }
  if (msg.role !== 'assistant') return { ...base, role: 'user' }
  return {
    ...base,
    role: 'assistant',
    savedConversationId: conversationId,
    parts: readAnswerParts(msg.metadata?.parts_version, msg.metadata?.parts, base.content),
    sources: ensureFlatSources(msg.sources as RawCitationItem[] | undefined),
    streamingState: 'complete',
  }
}

export function useChat() {
  const { activeConversationId, setActiveConversation } = useConversationStore()
  const queryClient = useQueryClient()
  const { isAuthenticated } = useAuthStore()
  // Select stable actions only: the whole store would change on every update and loop with ChatView.
  const replaceSourcesForConversation = useSourcesStore((state) => state.replaceForConversation)
  const resetSources = useSourcesStore((state) => state.reset)

  const [mounted, setMounted] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [isCreatingConversation, setIsCreatingConversation] = useState(false)
  /** A first question whose conversation could not be created; "Thử lại" sends it again */
  const [failedMessage, setFailedMessage] = useState<{ content: string; documentIds?: string[] } | null>(null)

  const abortControllerRef = useRef<AbortController | null>(null)
  const stateBuilderRef = useRef<StateBuilder | null>(null)
  const assistantMsgIdRef = useRef<string | null>(null)
  /** The new conversation is already shown locally: do not reload it from the server */
  const skipConversationLoadForRef = useRef<string | null>(null)
  /** Cleared when the user stops (or leaves) while the first question's conversation is being created */
  const firstQuestionPendingRef = useRef(false)

  const patchMessage = useCallback((id: string, patch: Partial<Message>) => {
    setMessages((prev) => prev.map((msg) => (msg.id === id ? { ...msg, ...patch } : msg)))
  }, [])

  const cleanup = useCallback(() => {
    abortControllerRef.current?.abort()
    abortControllerRef.current = null
    stateBuilderRef.current?.reset()
    stateBuilderRef.current = null
    assistantMsgIdRef.current = null
    setIsLoading(false)
  }, [])

  /** Freeze the current answer: complete if the server saved it, otherwise a stopped, unsaved draft. */
  const finishCurrentAssistantMessage = useCallback(() => {
    const id = assistantMsgIdRef.current
    if (!id) return
    const builder = stateBuilderRef.current
    const saved = builder?.getState().finalized === true
    if (!saved) builder?.stop()
    setMessages((prev) => prev.map((msg) => msg.id === id
      ? { ...msg, streamingState: saved ? 'complete' : 'stopped', isStreaming: false, unsaved: !saved, sources: saved ? msg.sources : undefined }
      : msg
    ))
  }, [])

  const streamAnswer = useCallback(async (content: string, conversationId: string, userId: string, assistantId: string, documentIds?: string[]) => {
    const abortController = new AbortController()
    const builder = createStreamingStateBuilder()
    abortControllerRef.current = abortController
    stateBuilderRef.current = builder
    assistantMsgIdRef.current = assistantId
    setIsLoading(true)
    const fail = (text: string) => patchMessage(assistantId, {
      content: `❌ ${text}`, streamingState: 'error', isStreaming: false, unsaved: true, sources: undefined,
    })

    try {
      let tokens = 0
      for await (const { type, data } of chatAPI.streamMessage(content, conversationId, abortController.signal, documentIds)) {
        if (abortController.signal.aborted || abortControllerRef.current !== abortController) break
        if (type === 'error') {
          const message = streamErrorMessage(data)
          setError(message)
          fail(`Error: ${message}`)
          return
        }
        builder.processChunk(type, data)
        const state = builder.getState()
        patchMessage(assistantId, {
          content: state.content,
          parts: state.parts,
          toolLabel: state.toolLabel,
          sources: state.sources.length > 0 ? [...state.sources] : undefined,
          streamingState: state.status,
          isStreaming: !['complete', 'stopped', 'error'].includes(state.status),
        })
        if (type === 'done') {
          const saved = data as { message_id?: unknown; conversation_id?: unknown } | null
          if (saved?.conversation_id === conversationId && typeof saved.message_id === 'string' && saved.message_id) {
            patchMessage(assistantId, { id: saved.message_id, savedConversationId: conversationId })
          }
          patchMessage(userId, { unsaved: false })
          // A new conversation, or one just named after its first question, appears in the sidebar.
          void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY })
          break
        }
        if (type === 'token' && ++tokens % STREAM_PAINT_INTERVAL_TOKENS === 0) await waitForNextPaint()
      }
      if (!abortController.signal.aborted && !builder.getState().finalized) fail(DISCONNECTED)
    } catch (err: unknown) {
      if (isAbortError(err) || abortController.signal.aborted) {
        if (assistantMsgIdRef.current === assistantId) finishCurrentAssistantMessage()
        return
      }
      const message = errorMessage(err, 'Failed to send message. Please check your connection.')
      setError(message)
      fail(message)
    } finally {
      if (abortControllerRef.current === abortController) {
        abortControllerRef.current = null
        setIsLoading(false)
      }
    }
  }, [finishCurrentAssistantMessage, patchMessage, queryClient])

  const loadConversation = useCallback(async (id: string) => {
    try {
      const conversation = await conversationsAPI.get(id)
      if (useConversationStore.getState().activeConversationId !== id) return
      setMessages(conversation.messages.map((message) => savedMessage(message, id)))
    } catch (err) {
      if (useConversationStore.getState().activeConversationId === id) setError(errorMessage(err, 'Không tải được cuộc trò chuyện.'))
    }
  }, [])

  useEffect(() => { setMounted(true) }, [])

  useEffect(() => () => {
    firstQuestionPendingRef.current = false
    cleanup()
  }, [cleanup])

  // Switching to another conversation loads it (except the one just created here).
  useEffect(() => {
    if (!activeConversationId || !mounted || !isAuthenticated || isCreatingConversation) return
    if (skipConversationLoadForRef.current === activeConversationId) {
      skipConversationLoadForRef.current = null
      return
    }
    skipConversationLoadForRef.current = null
    cleanup()
    setError(null)
    setMessages([])
    replaceSourcesForConversation(activeConversationId, [])
    loadConversation(activeConversationId)
  }, [activeConversationId, mounted, isAuthenticated, isCreatingConversation, cleanup, loadConversation, replaceSourcesForConversation])

  // A new chat starts empty. Not re-run when creating the first conversation ends: a failed creation
  // must keep its error and retry button.
  useEffect(() => {
    if (activeConversationId || !mounted || !isAuthenticated) return
    cleanup()
    setFailedMessage(null)
    setError(null)
    setMessages([])
    resetSources()
  }, [activeConversationId, mounted, isAuthenticated, cleanup, resetSources])

  const sendFirstQuestion = useCallback(async (content: string, documentIds?: string[]) => {
    const [user, assistant] = newTurn(content, true)
    assistantMsgIdRef.current = assistant.id
    firstQuestionPendingRef.current = true
    setIsLoading(true)
    setIsCreatingConversation(true)
    setMessages((prev) => [...prev, user, assistant])
    try {
      const { id } = await conversationsAPI.create('web')
      const url = new URL(window.location.href)
      url.searchParams.set('id', id)
      window.history.replaceState({}, '', url.toString())
      skipConversationLoadForRef.current = id
      setActiveConversation(id)
      setMessages((prev) => prev.map((msg) => (msg.isOptimistic ? { ...msg, isOptimistic: false } : msg)))
      setIsCreatingConversation(false)
      if (!firstQuestionPendingRef.current) return // stopped while the conversation was being created
      firstQuestionPendingRef.current = false
      await streamAnswer(content, id, user.id, assistant.id, documentIds)
    } catch (err: unknown) {
      firstQuestionPendingRef.current = false
      setError(errorMessage(err, 'Failed to create conversation. Please try again.'))
      setFailedMessage({ content, documentIds })
      setIsCreatingConversation(false)
      setMessages((prev) => prev.filter((msg) => msg.id !== user.id && msg.id !== assistant.id))
      setIsLoading(false)
    }
  }, [setActiveConversation, streamAnswer])

  const sendMessage = useCallback(async (raw: string, documentIds?: string[]) => {
    const content = raw.trim()
    if (!content || isLoading || isCreatingConversation) return
    setError(null)
    setFailedMessage(null)
    if (!activeConversationId) {
      await sendFirstQuestion(content, documentIds)
      return
    }
    cleanup()
    const [user, assistant] = newTurn(content, false)
    setMessages((prev) => [...prev, user, assistant])
    await streamAnswer(content, activeConversationId, user.id, assistant.id, documentIds)
  }, [activeConversationId, cleanup, isCreatingConversation, isLoading, sendFirstQuestion, streamAnswer])

  const retryMessage = useCallback(() => {
    if (failedMessage) sendMessage(failedMessage.content, failedMessage.documentIds)
  }, [failedMessage, sendMessage])

  const stopGenerating = useCallback(() => {
    firstQuestionPendingRef.current = false
    abortControllerRef.current?.abort()
    abortControllerRef.current = null
    finishCurrentAssistantMessage()
    setIsLoading(false)
  }, [finishCurrentAssistantMessage])

  return {
    messages,
    isLoading,
    error,
    isOptimistic: isCreatingConversation,
    sendMessage,
    stopGenerating,
    retryMessage,
    activeConversationId,
    isRetryable: failedMessage !== null,
  }
}
