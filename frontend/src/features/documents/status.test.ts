import { describe, expect, it } from 'vitest'
import { canReprocess, pageSummary, processingLabel } from '@/features/documents/status'

describe('document status labels', () => {
  it('names the processing stage', () => {
    expect(processingLabel({ status: 'processing', stage: 'parsing' })).toBe('Đang đọc tài liệu')
    expect(processingLabel({ status: 'processing', stage: 'indexing' })).toBe('Đang lập chỉ mục')
    expect(processingLabel({ status: 'processing', stage: null })).toBe('Đang xử lý')
    expect(processingLabel({ status: 'uploading' })).toBe('Đang tải')
  })

  it('summarises pages and OCR pages', () => {
    expect(pageSummary({ page_count: 12, ocr_page_count: 3 })).toBe('12 trang · 3 trang cần OCR')
    expect(pageSummary({ page_count: 4, ocr_page_count: 0 })).toBe('4 trang')
    expect(pageSummary({ page_count: null })).toBeNull()
  })

  it('allows reprocessing only finished documents', () => {
    expect(canReprocess({ status: 'failed' })).toBe(true)
    expect(canReprocess({ status: 'completed' })).toBe(true)
    expect(canReprocess({ status: 'processing' })).toBe(false)
    expect(canReprocess({ status: 'cancelled' })).toBe(false)
  })
})
