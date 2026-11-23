'use client'

import { useCallback } from 'react'
import { useRouter } from 'next/navigation'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useSourcesStore } from '@/features/chat/stores/sources-store'

/** Leave the current conversation (it stays in history) and open an empty chat. */
export function useNewChat() {
  const router = useRouter()
  const setActiveConversation = useConversationStore((state) => state.setActiveConversation)
  const resetSources = useSourcesStore((state) => state.reset)
  return useCallback(() => {
    setActiveConversation(null)
    resetSources()
    router.push('/conversation')
  }, [resetSources, router, setActiveConversation])
}
