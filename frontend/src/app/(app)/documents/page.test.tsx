import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import DocumentsPage from './page'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI, type Document } from '@/features/documents/api'
import { QueryWrapper } from '@/test/query-wrapper'

let folderId: string | null = null
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(folderId ? { folder: folderId } : {}) }))

afterEach(() => {
  folderId = null
  useAuthStore.setState({ user: null })
  vi.restoreAllMocks()
})

it('lists all uploads in the sidebar library, keeps them visible after moving, and filters a folder', async () => {
  useAuthStore.setState({ user: { id: 'owner', email: 'owner@test.invalid', role: 'user' } })
  const folder = { id: 'project', name: 'Dự án' }
  let docs: Document[] = ['new', 'grouped', 'other'].map((id) => ({
    id, filename: id + '.pdf', folder_id: id === 'grouped' ? folder.id : null, status: 'completed',
    created_at: '2026-11-27', file_type: 'pdf', file_size: 512,
  }))
  vi.spyOn(documentsAPI, 'list').mockImplementation(async () => docs)
  vi.spyOn(documentsAPI, 'folders').mockResolvedValue([folder])
  const move = vi.spyOn(documentsAPI, 'move').mockImplementation(async (ids, target) => {
    docs = docs.map((doc) => ids.includes(doc.id) ? { ...doc, folder_id: target } : doc)
  })
  const open = () => render(<QueryWrapper><DocumentsPage /></QueryWrapper>)
  const page = open()
  await screen.findByRole('button', { name: 'grouped.pdf' })
  expect(page.container.querySelector('input[type=file]')).toBeNull()
  expect(screen.getByRole('heading', { name: 'Tất cả tài liệu' })).toBeVisible()
  fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn new.pdf' }))
  fireEvent.click(screen.getByRole('button', { name: 'Chuyển 1 tệp' }))
  const dialog = within(screen.getByRole('dialog'))
  fireEvent.change(dialog.getByRole('combobox'), { target: { value: folder.id } })
  fireEvent.click(dialog.getByRole('button', { name: 'Chuyển tệp' }))
  await waitFor(() => expect(move).toHaveBeenCalledWith(['new'], folder.id))
  await screen.findByRole('link', { name: 'Dự án 2 tệp' })
  expect(screen.getByRole('button', { name: 'new.pdf' })).toBeVisible()
  expect(screen.getByRole('button', { name: 'other.pdf' })).toBeVisible()
  page.unmount()

  folderId = folder.id
  open()
  await screen.findByRole('button', { name: 'new.pdf' })
  expect(screen.queryByRole('button', { name: 'other.pdf' })).toBeNull()
  expect(screen.getByRole('link', { name: 'Tất cả tài liệu' })).toHaveAttribute('href', '/documents')
})
