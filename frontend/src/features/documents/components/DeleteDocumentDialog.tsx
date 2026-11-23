'use client'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import type { Document } from '@/features/documents/api'

interface DeleteDocumentDialogProps {
  document: Document | null
  busy: boolean
  onConfirm: () => void
  onDismiss: () => void
}

export function DeleteDocumentDialog({ document, busy, onConfirm, onDismiss }: DeleteDocumentDialogProps) {
  return (
    <ConfirmDialog
      open={document !== null}
      busy={busy}
      title="Xoá tài liệu?"
      description={`Tài liệu “${document?.filename ?? ''}” sẽ bị xoá khỏi thư viện và không còn được dùng để tra cứu trong chat.`}
      confirmLabel="Xoá tài liệu"
      busyLabel="Đang xoá"
      confirmClassName="bg-destructive text-destructive-foreground hover:bg-destructive/90"
      onConfirm={onConfirm}
      onDismiss={onDismiss}
    />
  )
}
