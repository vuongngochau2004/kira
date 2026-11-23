'use client'

import { useQuery } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI } from '@/features/documents/api'

export const DOCUMENTS_KEY = ['documents'] as const

/** The user's documents for counts and search; the documents page keeps it fresh while it polls. */
export function useDocumentList() {
  const { isAuthenticated } = useAuthStore()
  return useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: () => documentsAPI.list(),
    enabled: isAuthenticated,
  })
}
