'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'

export default function RegisterPage() {
  const router = useRouter()

  useEffect(() => {
    router.replace('/')
  }, [router])

  return (
    <div className="flex min-h-dvh items-center justify-center bg-background text-[13px] text-muted-foreground">
      Đang tải...
    </div>
  )
}
