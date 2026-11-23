'use client'

import { useState } from 'react'
import { Loader2, RotateCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { documentsAPI } from '@/features/documents/api'

/** Parse and index a finished document again, then let the caller refresh the list. */
export function ReprocessButton({ documentId, filename, onQueued }: {
  documentId: string
  filename: string
  onQueued: () => void | Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const reprocess = async (): Promise<void> => {
    setBusy(true)
    setError(null)
    try {
      await documentsAPI.reprocess(documentId)
      await onQueued()
    } catch {
      setError('Không thể xử lý lại tài liệu')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={`Xử lý lại ${filename}`}
      title={error ?? 'Xử lý lại (đọc và lập chỉ mục lại)'}
      disabled={busy}
      className={error ? 'h-8 w-8 text-rose-500' : 'h-8 w-8 text-muted-foreground hover:text-foreground'}
      onClick={(event) => {
        event.stopPropagation()
        void reprocess()
      }}
    >
      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCw className="h-4 w-4" />}
    </Button>
  )
}
