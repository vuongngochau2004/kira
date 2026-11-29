/** How a document's state reads on the documents page. */
import type { Document } from '@/features/documents/api'
import { parseDocumentTime } from '@/features/documents/file-types'

export type StatusTone = 'busy' | 'ok' | 'error' | 'muted'

interface StatusView {
  label: string
  tone: StatusTone
  /** Seconds in the current stage while busy */
  elapsedSeconds: number | null
}

export function processingLabel(doc: Pick<Document, 'status' | 'stage'>): string {
  if (doc.status === 'uploading') return 'Đang tải lên'
  if (doc.stage === 'ocr') return 'Đang đọc bằng OCR'
  if (doc.stage === 'parsing') return 'Đang đọc tài liệu'
  if (doc.stage === 'indexing') return 'Đang lập chỉ mục'
  return 'Đang xử lý'
}

/** ``uploadStartedAt``: the browser is still sending this file. */
export function statusView(doc: Document, uploadStartedAt: number | undefined, now: number): StatusView {
  if (uploadStartedAt !== undefined || doc.status === 'uploading' || doc.status === 'processing') {
    // The server touches updated_at when a stage starts, so this times the current stage.
    const start = uploadStartedAt ?? parseDocumentTime(doc.updated_at)
    return {
      label: uploadStartedAt !== undefined ? 'Đang tải lên' : processingLabel(doc),
      tone: 'busy',
      elapsedSeconds: start ? Math.max(0, (now - start) / 1000) : null,
    }
  }
  if (doc.status === 'completed') return { label: 'Sẵn sàng', tone: 'ok', elapsedSeconds: null }
  if (doc.status === 'failed') return { label: 'Lỗi', tone: 'error', elapsedSeconds: null }
  if (doc.status === 'cancelled') return { label: 'Đã dừng', tone: 'muted', elapsedSeconds: null }
  return { label: 'Chờ xử lý', tone: 'muted', elapsedSeconds: null }
}

/** The line under the file name: why it failed, or how many pages still need OCR. */
export function documentNote(doc: Document): { text: string; error: boolean } | null {
  if (doc.status === 'failed') return { text: doc.error_message || 'Xử lý tài liệu thất bại', error: true }
  if (doc.ocr_page_count) return { text: `${doc.ocr_page_count} trang cần OCR`, error: false }
  return null
}

export function canReprocess(doc: Pick<Document, 'status'>): boolean {
  // A cancelled document's file was deleted, so there is nothing left to process.
  return doc.status === 'completed' || doc.status === 'failed'
}

export function isBusy(doc: Pick<Document, 'status'>): boolean {
  return doc.status === 'uploading' || doc.status === 'processing'
}
