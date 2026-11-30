import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { MessageRow } from '@/features/chat/components/MessageRow'
import { SourcePanel } from '@/features/chat/sources/SourcePanel'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import { documentsAPI } from '@/features/documents/api'
import type { Message } from '@/features/chat/types'
import { QueryWrapper } from '@/test/query-wrapper'

const handlers = { isLoading: false, copied: false, onCitationClick: vi.fn(), onCopy: vi.fn(), onEdit: vi.fn() }
const at = new Date('2026-11-30T00:00:00Z')

beforeEach(() => useSourcesStore.getState().reset())

it('shows the files sent with a question and opens one in the side panel', async () => {
  vi.spyOn(documentsAPI, 'getText').mockResolvedValue({ markdown: '## Quy trình\n\nNộp hồ sơ.' })
  const question: Message = {
    id: 'q1', role: 'user', content: 'Vẽ quy trình', timestamp: at,
    attachments: [{ id: 'd1', filename: 'Sổ tay.md', file_type: 'md' }],
  }
  render(<QueryWrapper><MessageRow message={question} {...handlers} /><SourcePanel /></QueryWrapper>)

  fireEvent.click(screen.getByRole('button', { name: 'Xem Sổ tay.md' }))

  expect(useSourcesStore.getState()).toMatchObject({ isOpen: true, document: { id: 'd1' } })
  expect(await screen.findByText('Nộp hồ sơ.')).toBeVisible()
  expect(documentsAPI.getText).toHaveBeenCalledWith('d1')
  vi.restoreAllMocks()
})

it('lists steps live, then folds them, keeping a failed turn open', () => {
  const steps = [
    { label: 'Đọc tài liệu', state: 'done' as const, detail: 'Sổ tay.md · đoạn 1–40/90 · còn tiếp' },
    { label: 'Tạo sơ đồ', state: 'failed' as const, detail: 'Chưa đọc đủ phạm vi tài liệu để vẽ sơ đồ hoàn chỉnh.' },
  ]
  const answer: Message = { id: 'a1', role: 'assistant', content: 'Chưa đọc hết', timestamp: at, steps }
  const { rerender } = render(<MessageRow message={{ ...answer, isStreaming: true }} {...handlers} />)
  expect(screen.getByText(/đoạn 1–40\/90/)).toBeVisible()

  rerender(<MessageRow message={{ ...answer, isStreaming: false }} {...handlers} />)
  const toggle = screen.getByRole('button', { name: /Đã thực hiện 2 bước/ })
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByText(/Chưa đọc đủ phạm vi/)).toBeVisible()
  fireEvent.click(toggle)
  expect(screen.queryByText(/Chưa đọc đủ phạm vi/)).toBeNull()
})
