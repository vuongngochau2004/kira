'use client'

import { useQuery } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI } from '@/features/documents/api'
import { isBusy } from '@/features/documents/status'

export const documentKey = (owner?: string) => ['documents', owner] as const

export function useDocumentList(poll = false) {
  const owner = useAuthStore((state) => state.user?.id)
  return useQuery({
    queryKey: documentKey(owner),
    queryFn: documentsAPI.list,
    enabled: Boolean(owner),
    refetchInterval: (query) => poll && query.state.data?.some(isBusy) ? 4000 : false,
  })
}
