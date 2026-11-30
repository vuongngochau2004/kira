import { describe, expect, it } from 'vitest'
import { isBusy, processingLabel } from '@/features/documents/status'

describe('attachment status', () => {
  it('names the processing stage', () => {
    expect(processingLabel({ status: 'uploading', stage: null })).toBe('Đang tải lên')
    expect(processingLabel({ status: 'processing', stage: 'parsing' })).toBe('Đang đọc tài liệu')
    expect(processingLabel({ status: 'processing', stage: 'ocr' })).toBe('Đang đọc bằng OCR')
    expect(processingLabel({ status: 'processing', stage: null })).toBe('Đang xử lý')
  })

  it('treats uploading and processing as busy', () => {
    expect(isBusy({ status: 'processing' })).toBe(true)
    expect(isBusy({ status: 'completed' })).toBe(false)
  })
})
