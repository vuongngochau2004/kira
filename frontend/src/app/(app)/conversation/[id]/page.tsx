'use client'

import { useEffect } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { isValidUUID } from '@/lib/utils/uuid'

export default function ConversationIdPage() {
  const params = useParams()
  const router = useRouter()
  const id = params.id as string

  useEffect(() => {
    if (!id) {
      router.replace('/conversation')
      return
    }

    // Validate UUID format
    if (!isValidUUID(id)) {
        router.replace('/conversation')
      return
    }

    // Redirect to new query param format
    router.replace(`/conversation?id=${id}`)
  }, [id, router])

  return null
}
