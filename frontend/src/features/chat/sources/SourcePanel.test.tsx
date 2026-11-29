import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ensureFlatSources } from '@/features/chat/streaming'
import { SourcePanel } from '@/features/chat/sources/SourcePanel'
import { useSourcesStore } from '@/features/chat/stores/sources-store'

describe('SourcePanel', () => {
  it('names the cited article, its document and validity, and links to vbpl.vn', () => {
    const sources = ensureFlatSources([{
      number: 1, chunk_id: 'c1', document_id: 'd1', filename: '45/2019/QH14.html', title: 'Bộ Luật lao động',
      text: 'Điều 35. Quyền đơn phương chấm dứt…', heading_path: ['Chương III', 'Điều 35. Quyền đơn phương'],
      document_number: '45/2019/QH14', provision: 'D35', status_name: 'Hết hiệu lực một phần',
      source_url: 'https://vbpl.vn/van-ban/chi-tiet/139264',
    }]) ?? []
    useSourcesStore.getState().openSource(sources, 0)

    render(<QueryClientProvider client={new QueryClient()}><SourcePanel /></QueryClientProvider>)

    expect(screen.getByText('Điều 35')).toBeTruthy()
    expect(screen.getByText('Hết hiệu lực một phần')).toBeTruthy()
    expect(screen.getByTitle('45/2019/QH14 Bộ Luật lao động')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Xem văn bản trên vbpl.vn' }).getAttribute('href')).toBe('https://vbpl.vn/van-ban/chi-tiet/139264')
    expect(screen.queryByRole('button', { name: 'Mở tài liệu' })).toBeNull()
  })
})
