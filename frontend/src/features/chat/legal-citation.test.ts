import { describe, expect, it } from 'vitest'
import { legalCitation, provisionLabel } from '@/features/chat/legal-citation'

describe('legal citations', () => {
  it('names articles, clauses and points the Vietnamese way', () => {
    expect(provisionLabel('D35')).toBe('Điều 35')
    expect(provisionLabel('D35.K2')).toBe('Điều 35 khoản 2')
    expect(provisionLabel('D3a.K1.đ')).toBe('Điều 3a khoản 1 điểm đ')
    expect(provisionLabel('')).toBe('')
  })

  it('reads the legal fields of a corpus citation and ignores attachments', () => {
    expect(legalCitation({ document_number: '45/2019/QH14', provision: 'D35', status_name: 'Còn hiệu lực', source_url: 'https://vbpl.vn/van-ban/chi-tiet/139264' }))
      .toEqual({ documentNumber: '45/2019/QH14', provision: 'D35', status: 'Còn hiệu lực', url: 'https://vbpl.vn/van-ban/chi-tiet/139264' })
    expect(legalCitation({ filename: 'hop-dong.pdf' })).toBeUndefined()
  })
})
