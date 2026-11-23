'use client'

import { useCallback, useEffect, useRef, type RefObject } from 'react'
import type { Message } from '@/features/chat/types'

/**
 * Scrolling of the message log.
 *
 * A new question is scrolled to the top so its answer grows below it; otherwise the log follows the
 * stream unless the user scrolled up to read.
 */
export function useChatScroll(
  containerRef: RefObject<HTMLDivElement | null>,
  messages: Message[],
  busy: { isLoading: boolean; isOptimistic: boolean; welcomeVisible: boolean }
) {
  const { isLoading, isOptimistic, welcomeVisible } = busy
  const previousLengthRef = useRef(0)
  const previousUserMessageIdRef = useRef<string | null>(null)
  const initializedRef = useRef(false)
  const userScrolledRef = useRef(false)
  const topAlignedIdRef = useRef<string | null>(null)
  const pendingTopIdRef = useRef<string | null>(null)

  const scrollMessageToTop = useCallback((messageId: string) => {
    const container = containerRef.current
    if (!container) {
      pendingTopIdRef.current = messageId
      return
    }
    // Two frames: the new message must be laid out before its position is read.
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const target = container.querySelector<HTMLElement>(`[data-message-id="${CSS.escape(messageId)}"]`)
        if (!target) {
          pendingTopIdRef.current = messageId
          return
        }
        const top = container.scrollTop + target.getBoundingClientRect().top - container.getBoundingClientRect().top - 16
        container.scrollTo({ top: Math.max(top, 0), behavior: 'smooth' })
        pendingTopIdRef.current = null
        topAlignedIdRef.current = messageId
        userScrolledRef.current = false
      })
    })
  }, [containerRef])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    const onScroll = () => {
      userScrolledRef.current = container.scrollHeight - container.scrollTop > container.clientHeight + 100
    }
    container.addEventListener('scroll', onScroll)
    return () => container.removeEventListener('scroll', onScroll)
  }, [containerRef])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    const latestUser = [...messages].reverse().find((message) => message.role === 'user')
    const isNewMessage = messages.length > previousLengthRef.current
    const remember = () => {
      previousLengthRef.current = messages.length
      previousUserMessageIdRef.current = latestUser?.id ?? null
    }

    if (!initializedRef.current) {
      initializedRef.current = true
      // The log mounts with the first question of a new chat already in it: keep that question on top.
      if (latestUser && (isLoading || isOptimistic)) {
        pendingTopIdRef.current = latestUser.id
        scrollMessageToTop(latestUser.id)
      }
      remember()
      return
    }
    if (latestUser && latestUser.id !== previousUserMessageIdRef.current && (isLoading || isOptimistic)) {
      pendingTopIdRef.current = latestUser.id
      scrollMessageToTop(latestUser.id)
      remember()
      return
    }

    const keepQuestionAtTop = (isLoading || isOptimistic) && (topAlignedIdRef.current || pendingTopIdRef.current)
    if (!keepQuestionAtTop && (isNewMessage || (isLoading && !userScrolledRef.current))) {
      container.scrollTo({ top: container.scrollHeight, behavior: isNewMessage ? 'smooth' : 'auto' })
    }
    if (!isLoading) topAlignedIdRef.current = null
    remember()
  }, [containerRef, messages, isLoading, isOptimistic, scrollMessageToTop])

  useEffect(() => {
    if (!welcomeVisible && pendingTopIdRef.current) scrollMessageToTop(pendingTopIdRef.current)
  }, [welcomeVisible, messages, scrollMessageToTop])
}
