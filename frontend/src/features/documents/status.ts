/** How a chat attachment's processing state reads in the composer. */
import type { Document } from '@/features/documents/api'

export function processingLabel(doc: Pick<Document, 'status' | 'stage'>): string {
  if (doc.status === 'uploading') return 'Đang tải lên'
  if (doc.stage === 'ocr') return 'Đang đọc bằng OCR'
  if (doc.stage === 'parsing') return 'Đang đọc tài liệu'
  return 'Đang xử lý'
}

export function isBusy(doc: Pick<Document, 'status'>): boolean {
  return doc.status === 'uploading' || doc.status === 'processing'
}
