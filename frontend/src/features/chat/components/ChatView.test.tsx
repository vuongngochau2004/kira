import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ChatView } from '@/features/chat/components/ChatView'
import { QueryWrapper } from '@/test/query-wrapper'
import type { Message } from '@/features/chat/types'
import { useSourcesStore } from '@/features/chat/stores/sources-store'


const baseMessage: Message = {
  id: 'answer-1',
  role: 'assistant',
  content: 'Answer [1]',
  timestamp: new Date('2026-11-18T00:00:00Z'),
  sources: [{
    id: 'chunk-2',
    chunk_id: 'chunk-2',
    number: 1,
    title: 'report.pdf',
    content: 'Evidence',
    score: 0.9,
    document_id: 'doc-1',
    page_number: 3,
  }],
}

beforeEach(() => useSourcesStore.getState().reset())

describe('ChatView sources', () => {
  it('opens the selected final citation in the single source store', () => {
    render(<QueryWrapper><ChatView messages={[baseMessage]} isLoading={false} onSendMessage={vi.fn()} isNewChat={false} activeConversationId="conversation-1" /></QueryWrapper>)

    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn 1' }))
    const sourceState = useSourcesStore.getState()
    expect(sourceState.isOpen).toBe(true)
    expect(sourceState.activeSourceId).toBe('chunk-2')
    expect(sourceState.sources[0].page).toBe(3)
  })

  it('drops markers that point to no source', () => {
    render(<QueryWrapper><ChatView messages={[{ ...baseMessage, content: 'Answer [1] [7]' }]} isLoading={false} onSendMessage={vi.fn()} isNewChat={false} activeConversationId="conversation-1" /></QueryWrapper>)
    expect(screen.queryByRole('button', { name: 'Xem nguồn 7' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Xem nguồn 1' })).toBeTruthy()
  })

  it('does not expose sources of an answer that is still streaming', () => {
    render(<QueryWrapper><ChatView messages={[{ ...baseMessage, isStreaming: true }]} isLoading={false} onSendMessage={vi.fn()} isNewChat={false} activeConversationId="conversation-1" /></QueryWrapper>)

    expect(screen.queryByRole('button', { name: 'Xem nguồn 1' })).toBeNull()
    expect(useSourcesStore.getState().sources).toHaveLength(0)
  })
})
