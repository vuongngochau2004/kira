import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { legalAdminAPI, type LegalDocument } from '@/features/legal-admin/api'
import { LegalDocumentTable } from '@/features/legal-admin/components/LegalDocumentTable'

const doc: LegalDocument = {
  id: 'd1', filename: '45/2019/QH14.html', file_type: 'html', status: 'completed', stage: null,
  error_message: null, chunk_count: 298, page_count: null, ocr_page_count: null, created_at: '', updated_at: '',
  legal: {
    number: '45/2019/QH14', title: 'Bộ Luật lao động', status: 'HHL1P', source_url: 'https://vbpl.vn/van-ban/chi-tiet/139264',
    parser_warnings: ['unbalanced_quotes'],
  },
}

describe('LegalDocumentTable', () => {
  it('shows progress and parser warnings, and changes validity through the API', async () => {
    const update = vi.spyOn(legalAdminAPI, 'update').mockResolvedValue({ id: 'd1', legal: {} })
    const changed = vi.fn()
    render(<LegalDocumentTable documents={[doc]} onChanged={changed} />)

    expect(screen.getByText('Sẵn sàng')).toBeTruthy()
    expect(screen.getByText(/Ngoặc kép không cân/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Tình trạng hiệu lực của 45/2019/QH14'), { target: { value: 'HHL' } })

    await vi.waitFor(() => expect(changed).toHaveBeenCalled())
    expect(update).toHaveBeenCalledWith('d1', { status: 'HHL' })
  })
})
