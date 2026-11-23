import { describe, expect, it } from 'vitest'
import { readableExcerpt } from '@/features/chat/sources/excerpt'

describe('readableExcerpt', () => {
  it('turns markdown table rows into dot-separated cells and drops separators', () => {
    const text = 'Thời hạn\n| Thủ tục | Số ngày |\n| --- | :---: |\n| Cấp bản sao | 3 |\n'
    expect(readableExcerpt(text)).toBe('Thời hạn\nThủ tục · Số ngày\nCấp bản sao · 3')
  })

  it('leaves plain text unchanged', () => {
    expect(readableExcerpt('  Điều 1. Phạm vi\nnội dung  ')).toBe('Điều 1. Phạm vi\nnội dung')
  })
})
