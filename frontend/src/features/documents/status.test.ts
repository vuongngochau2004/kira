import { describe, expect, it } from 'vitest'
import type { Document } from '@/features/documents/api'
import { canReprocess, documentNote, processingLabel, statusView } from '@/features/documents/status'

const doc = (status: string, extra: Partial<Document> = {}) =>
  ({ id: 'd1', filename: 'a.pdf', file_type: 'pdf', file_size: 1, status, created_at: '2026-11-24T07:00:00', updated_at: '2026-11-24T08:00:00', ...extra }) as Document
const now = Date.UTC(2026, 10, 24, 8, 1)

describe('document status', () => {
  it('names the processing stage', () => {
    expect(processingLabel({ status: 'processing', stage: 'parsing' })).toBe('Đang đọc tài liệu')
    expect(processingLabel({ status: 'processing', stage: 'indexing' })).toBe('Đang lập chỉ mục')
    expect(processingLabel({ status: 'processing', stage: null })).toBe('Đang xử lý')
  })

  it('times the upload or the current stage', () => {
    expect(statusView(doc('processing', { stage: 'indexing' }), undefined, now)).toEqual({ label: 'Đang lập chỉ mục', tone: 'busy', elapsedSeconds: 60 })
    expect(statusView(doc('completed'), now - 5000, now)).toEqual({ label: 'Đang tải lên', tone: 'busy', elapsedSeconds: 5 })
    expect(statusView(doc('completed'), undefined, now).tone).toBe('ok')
    expect(statusView(doc('failed'), undefined, now).tone).toBe('error')
  })

  it('explains failures and pages that need OCR', () => {
    expect(documentNote(doc('failed', { error_message: 'cần OCR' }))).toEqual({ text: 'cần OCR', error: true })
    expect(documentNote(doc('completed', { ocr_page_count: 4 }))).toEqual({ text: '4 trang cần OCR', error: false })
    expect(documentNote(doc('completed'))).toBeNull()
  })

  it('allows reprocessing only finished documents', () => {
    expect(canReprocess({ status: 'failed' })).toBe(true)
    expect(canReprocess({ status: 'completed' })).toBe(true)
    expect(canReprocess({ status: 'processing' })).toBe(false)
    expect(canReprocess({ status: 'cancelled' })).toBe(false)
  })
})
