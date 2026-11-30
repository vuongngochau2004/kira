import { describe, expect, it } from 'vitest'
import { parseUrls, progressLabel } from '@/features/legal-admin/api'

describe('legal admin helpers', () => {
  it('reads one URL per line or separated by commas, once each', () => {
    expect(parseUrls(' https://vbpl.vn/van-ban/chi-tiet/1\nhttps://vbpl.vn/van-ban/chi-tiet/2, https://vbpl.vn/van-ban/chi-tiet/1 \n'))
      .toEqual(['https://vbpl.vn/van-ban/chi-tiet/1', 'https://vbpl.vn/van-ban/chi-tiet/2'])
  })

  it('names each processing stage', () => {
    expect(progressLabel({ status: 'processing', stage: 'fetching' })).toBe('Đang tải từ vbpl.vn')
    expect(progressLabel({ status: 'processing', stage: 'indexing' })).toBe('Đang lập chỉ mục')
    expect(progressLabel({ status: 'completed', stage: null })).toBe('Sẵn sàng')
    expect(progressLabel({ status: 'failed', stage: null })).toBe('Lỗi')
  })
})
