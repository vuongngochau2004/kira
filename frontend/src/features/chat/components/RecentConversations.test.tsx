import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RecentConversations } from '@/features/chat/components/RecentConversations'

const state = vi.hoisted(() => ({
  conversations: [] as { id: string; title: string }[],
  remove: vi.fn(),
}))

vi.mock('@/features/chat/hooks/use-conversations', () => ({
  useConversations: () => ({ data: state.conversations, isLoading: false }),
  useDeleteConversation: () => ({ isPending: false, mutate: state.remove }),
}))
vi.mock('@/features/chat/stores/conversation-store', () => ({
  useConversationStore: (select: (value: { activeConversationId: string | null }) => unknown) =>
    select({ activeConversationId: null }),
}))

function openDeleteDialog(title: string) {
  fireEvent.keyDown(screen.getByRole('button', { name: `Thao tác với ${title}` }), { key: 'Enter' })
  fireEvent.click(screen.getByRole('menuitem', { name: 'Xoá' }))
}

describe('RecentConversations delete flow', () => {
  beforeEach(() => {
    state.conversations = [
      { id: 'a', title: 'First' },
      { id: 'b', title: 'Second' },
    ]
    state.remove.mockReset()
    // The server removes the row, then the list refetches without it.
    state.remove.mockImplementation((id: string, options: { onSuccess: () => void }) => {
      state.conversations = state.conversations.filter((conversation) => conversation.id !== id)
      options.onSuccess()
    })
  })

  it('leaves the page clickable after a conversation is deleted', async () => {
    const { rerender } = render(<RecentConversations />)

    openDeleteDialog('First')
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Xoá' }))
    rerender(<RecentConversations />)

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(state.remove).toHaveBeenCalledWith('a', expect.anything())
    expect(document.body.style.pointerEvents).not.toBe('none')
    expect(document.querySelectorAll('[aria-hidden="true"][data-aria-hidden="true"]')).toHaveLength(0)
  })

  it('leaves the page clickable after the last conversation is deleted', async () => {
    state.conversations = [{ id: 'a', title: 'Only' }]
    const { rerender } = render(<RecentConversations />)

    openDeleteDialog('Only')
    fireEvent.click(await screen.findByRole('button', { name: 'Xoá' }))
    rerender(<RecentConversations />)

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(screen.getByText('Chưa có cuộc trò chuyện nào.')).toBeInTheDocument()
    expect(document.body.style.pointerEvents).not.toBe('none')
  })

  it('leaves the page clickable after the delete dialog is cancelled', async () => {
    render(<RecentConversations />)

    openDeleteDialog('Second')
    fireEvent.click(await screen.findByRole('button', { name: 'Huỷ' }))

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(state.remove).not.toHaveBeenCalled()
    expect(document.body.style.pointerEvents).not.toBe('none')
  })
})
