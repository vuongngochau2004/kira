/** Labels for a document's processing state, shared by the documents page. */
import type { Document } from '@/features/documents/api'

export function processingLabel(doc: Pick<Document, 'status' | 'stage'>): string {
  if (doc.status === 'uploading') return 'Đang tải'
  if (doc.stage === 'parsing') return 'Đang đọc tài liệu'
  if (doc.stage === 'indexing') return 'Đang lập chỉ mục'
  return 'Đang xử lý'
}

/** "12 trang · 3 trang cần OCR", or null before the document was parsed. */
export function pageSummary(doc: Pick<Document, 'page_count' | 'ocr_page_count'>): string | null {
  if (!doc.page_count) return null
  const ocr = doc.ocr_page_count ? ` · ${doc.ocr_page_count} trang cần OCR` : ''
  return `${doc.page_count} trang${ocr}`
}

export function canReprocess(doc: Pick<Document, 'status'>): boolean {
  // A cancelled document's file was deleted, so there is nothing left to process.
  return doc.status === 'completed' || doc.status === 'failed'
}
