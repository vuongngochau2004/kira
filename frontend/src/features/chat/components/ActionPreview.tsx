'use client'

import { useEffect, useRef, useState } from 'react'
import { buttonVariants } from '@/components/ui/button'
import { chatAPI } from '@/features/chat/api'
import type { PreparedAction } from '@/features/chat/answer-parts'
import { ApiError } from '@/lib/api/http'

const fieldNames = new Map([
  ['recipients', 'Người nhận'], ['scheduled', 'Thời gian'], ['subject', 'Tiêu đề'], ['body', 'Nội dung'],
])
const stateNames = {
  confirmed: 'Đã xác nhận', cancelled: 'Đã hủy', expired: 'Đã hết hạn',
  uncertain: 'Đang chờ đối chiếu kết quả',
}

export function ActionPreview({ initial, conversationId, messageId }: {
  initial: PreparedAction
  conversationId: string
  messageId: string
}) {
  const [action, setAction] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submitted = useRef(false)
  const expires = Date.parse(action.expires_at)

  useEffect(() => {
    if (action.state !== 'pending') return
    let timer: ReturnType<typeof setTimeout>
    const check = () => {
      const remaining = expires - Date.now()
      if (remaining > 0) timer = setTimeout(check, Math.min(remaining, 2_147_483_647))
      else setAction((current) => current.state === 'pending' ? { ...current, state: 'expired' } : current)
    }
    check()
    return () => clearTimeout(timer)
  }, [action.state, expires])

  async function decide(decision: 'confirm' | 'cancel') {
    if (submitted.current || action.state !== 'pending' || Date.now() >= expires) return
    submitted.current = true
    setBusy(true)
    setError('')
    try {
      const updated = await chatAPI.decideAction(conversationId, messageId, action, decision)
      setAction(updated)
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) setAction({ ...action, state: 'expired' })
      else setError('Chưa xác minh được trạng thái. Hãy tải lại cuộc trò chuyện để kiểm tra.')
    } finally {
      submitted.current = false
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 rounded-lg border bg-card p-3 text-[13px]">
      <dl className="space-y-2">
        {Object.entries(action.arguments).map(([key, value]) => (
          <div key={key}>
            <dt className="font-medium">{fieldNames.get(key) ?? key}</dt>
            <dd className="whitespace-pre-wrap break-words">{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</dd>
          </div>
        ))}
      </dl>
      {action.state === 'pending' ? (
        <>
          <p className="text-muted-foreground">Hết hạn lúc <time dateTime={action.expires_at}>{new Date(expires).toLocaleString('vi-VN')}</time>.</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={buttonVariants({ size: 'sm' })} disabled={busy || !!error} onClick={() => decide('confirm')}>Xác nhận thực hiện</button>
            <button type="button" className={buttonVariants({ size: 'sm', variant: 'outline' })} disabled={busy || !!error} onClick={() => decide('cancel')}>Hủy bản nháp</button>
          </div>
        </>
      ) : <p role="status" className="font-medium">{stateNames[action.state]}</p>}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
