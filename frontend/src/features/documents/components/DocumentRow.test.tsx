import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Document } from '@/features/documents/api'
import { DocumentRow } from '@/features/documents/components/DocumentRow'
import { documentTracking } from '@/features/documents/tracking'

vi.mock('@/features/documents/components/DocumentPagesDetail', () => ({ DocumentPagesDetail: () => null }))

const doc = (status: string, extra: Partial<Document> = {}) => ({
  id: 'd1', filename: 'Quyết định.pdf', file_type: 'pdf', file_size: 2048, status,
  chunk_count: 0, created_at: '2026-11-23T08:00:00', updated_at: '2026-11-23T08:00:00', ...extra,
}) as Document

function renderRow(document: Document, handlers = { onOpen: vi.fn(), onCancel: vi.fn(), onDelete: vi.fn() }) {
  const tracking = documentTracking(document, false, { now: Date.now(), activeUploadStarts: {}, documentStarts: {} })
  render(<DocumentRow doc={document} uploading={false} tracking={tracking} onReprocessed={vi.fn()} {...handlers} />)
  return handlers
}

describe('DocumentRow', () => {
  it('opens and deletes a completed document', () => {
    const handlers = renderRow(doc('completed', { chunk_count: 5 }))

    expect(screen.getByText('Sẵn sàng')).toBeTruthy()
    expect(screen.getByText('5 đoạn đã lập chỉ mục')).toBeTruthy()
    fireEvent.click(screen.getAllByRole('button', { name: 'Xem Quyết định.pdf' })[0])
    fireEvent.click(screen.getByRole('button', { name: 'Xoá Quyết định.pdf' }))
    expect(handlers.onOpen).toHaveBeenCalledOnce()
    expect(handlers.onDelete).toHaveBeenCalledOnce()
  })

  it('offers only cancelling while the document is processed', () => {
    const handlers = renderRow(doc('processing', { stage: 'indexing' }))

    expect(screen.getByText('Đang lập chỉ mục', { exact: false })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Xoá Quyết định.pdf' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Dừng/ }))
    expect(handlers.onCancel).toHaveBeenCalledOnce()
  })

  it('shows why processing failed', () => {
    renderRow(doc('failed', { error_message: 'No readable text found in the document' }))
    expect(screen.getByText('Thất bại').getAttribute('title')).toBe('No readable text found in the document')
    expect(screen.getByText('No readable text found in the document')).toBeTruthy()
  })
})
