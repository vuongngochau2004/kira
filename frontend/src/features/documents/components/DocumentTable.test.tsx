import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Document } from '@/features/documents/api'
import { DocumentTable } from '@/features/documents/components/DocumentTable'

vi.mock('@/features/documents/components/DocumentPagesDetail', () => ({ DocumentPagesDetail: () => <p>page detail</p> }))

const now = Date.UTC(2026, 10, 24, 8, 1)
const doc = (id: string, status: string, extra: Partial<Document> = {}) => ({
  id, filename: `${id}.pdf`, file_type: 'pdf', file_size: 2048, status, chunk_count: 0,
  created_at: '2026-11-24T07:00:00', updated_at: '2026-11-24T08:00:00', ...extra,
}) as Document

function setup(documents: Document[]) {
  const handlers = { onOpen: vi.fn(), onReprocess: vi.fn(), onCancel: vi.fn(), onDelete: vi.fn(), onSelect: vi.fn() }
  render(<DocumentTable documents={documents} selected={[]} now={now} {...handlers} />)
  return handlers
}

function openMenu(filename: string) {
  const trigger = screen.getByRole('button', { name: `Thao tác với ${filename}` })
  fireEvent.keyDown(trigger, { key: 'Enter' })
  return screen.getByRole('menu')
}

describe('DocumentTable', () => {
  it('shows state, pages and chunks, and why a document failed', () => {
    setup([
      doc('ready', 'completed', { page_count: 4, chunk_count: 12, ocr_page_count: 4 }),
      doc('broken', 'failed', { error_message: 'No readable text found' }),
      doc('busy', 'processing', { stage: 'indexing' }),
    ])

    expect(screen.getByText('Sẵn sàng')).toBeTruthy()
    expect(screen.getByText('4 trang cần OCR')).toBeTruthy()
    expect(screen.getByText('12')).toBeTruthy()
    expect(screen.getByText('No readable text found')).toBeTruthy()
    expect(screen.getByText('Đang lập chỉ mục')).toBeTruthy()
    expect(screen.getByText('1m 00s')).toBeTruthy()
  })

  it('offers only the actions the state allows', async () => {
    const handlers = setup([doc('ready', 'completed', { page_count: 2 }), doc('busy', 'processing')])

    const ready = openMenu('ready.pdf')
    expect(within(ready).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Xem', 'Chi tiết trang', 'Xử lý lại', 'Xoá'])
    fireEvent.click(within(ready).getByRole('menuitem', { name: 'Xoá' }))
    // Actions run once the menu has closed, so a dialog they open does not fight the menu for the page.
    await waitFor(() => expect(handlers.onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 'ready' })))

    const busy = openMenu('busy.pdf')
    expect(within(busy).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Xem', 'Dừng xử lý'])
  })

  it('shows page details under the row', async () => {
    setup([doc('ready', 'completed', { page_count: 2 })])
    fireEvent.click(within(openMenu('ready.pdf')).getByRole('menuitem', { name: 'Chi tiết trang' }))
    expect(await screen.findByText('page detail')).toBeTruthy()
  })
})
