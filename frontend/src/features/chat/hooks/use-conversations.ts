'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { conversationsAPI } from '@/features/chat/api'

export const CONVERSATIONS_KEY = ['conversations'] as const
const RECENT_LIMIT = 50

/** The user's most recent conversations, newest first (sidebar, palette, chat title). */
export function useConversations() {
  const { isAuthenticated } = useAuthStore()
  return useQuery({
    queryKey: CONVERSATIONS_KEY,
    queryFn: async () => (await conversationsAPI.list(1, RECENT_LIMIT)).items,
    enabled: isAuthenticated,
  })
}

/** Server-side title search, for the command palette. */
export function useConversationSearch(query: string) {
  const { isAuthenticated } = useAuthStore()
  const search = query.trim()
  return useQuery({
    queryKey: [...CONVERSATIONS_KEY, 'search', search],
    queryFn: async () => (await conversationsAPI.list(1, 8, search)).items,
    enabled: isAuthenticated && search.length > 0,
  })
}

export function useDeleteConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => conversationsAPI.delete(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY }),
  })
}
