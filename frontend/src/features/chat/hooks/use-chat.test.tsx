import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { chatAPI, conversationsAPI } from '@/features/chat/api'
import { useAuthStore } from '@/features/auth/store'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useChat } from '@/features/chat/hooks/use-chat'
import { QueryWrapper } from '@/test/query-wrapper'

vi.mock('@/features/chat/api', () => ({
  chatAPI: { streamMessage: vi.fn() },
  conversationsAPI: { create: vi.fn(), get: vi.fn() },
}))

beforeEach(() => {
  useConversationStore.setState({ activeConversationId: null })
  useAuthStore.setState({ isAuthenticated: true })
  vi.mocked(conversationsAPI.create).mockReset()
  vi.mocked(conversationsAPI.get).mockReset()
  vi.mocked(chatAPI.streamMessage).mockReset()
})

afterEach(() => {
  useConversationStore.setState({ activeConversationId: null })
  useAuthStore.setState({ isAuthenticated: false })
})

describe('useChat first conversation', () => {
  it('stops a first message while conversation creation is pending', async () => {
    const conversation = {
      id: 'conversation-1', user_id: 'user-1', title: null, source: 'web',
      status: 'active', created_at: '', updated_at: '', messages: [],
    }
    let resolveCreate: (value: typeof conversation) => void = () => undefined
    vi.mocked(conversationsAPI.create).mockImplementation(() => new Promise((resolve) => {
      resolveCreate = resolve
    }))
    vi.mocked(conversationsAPI.get).mockResolvedValue(conversation)

    const { result } = renderHook(() => useChat(), { wrapper: QueryWrapper })
    act(() => { void result.current.sendMessage('Question') })
    await waitFor(() => expect(result.current.isLoading).toBe(true))

    act(() => result.current.stopGenerating())
    expect(result.current.isLoading).toBe(false)
    expect(result.current.messages.find((message) => message.role === 'assistant')?.streamingState).toBe('stopped')
    expect(result.current.messages.find((message) => message.role === 'user')?.unsaved).toBe(true)

    await act(async () => { resolveCreate(conversation) })
    expect(chatAPI.streamMessage).not.toHaveBeenCalled()
    expect(result.current.messages.find((message) => message.role === 'assistant')?.streamingState).toBe('stopped')
  })

  it('keeps its local first answer and only reloads later conversation switches', async () => {
    const conversation = {
      id: 'conversation-1', user_id: 'user-1', title: null, source: 'web',
      status: 'active', created_at: '', updated_at: '',
    }
    vi.mocked(conversationsAPI.create).mockResolvedValue(conversation)
    vi.mocked(conversationsAPI.get).mockImplementation(async (id) => ({
      ...conversation,
      id,
      messages: [{
        id: `saved-${id}`, conversation_id: id, role: 'assistant',
        content: `Saved ${id}`, metadata: {}, created_at: new Date().toISOString(),
      }],
    }))
    vi.mocked(chatAPI.streamMessage).mockImplementation(async function* () {
      yield { type: 'status' as const, data: { stage: 'generating' } }
      yield { type: 'token' as const, data: { text: 'Fi' } }
      yield { type: 'token' as const, data: { text: 'nal' } }
      yield { type: 'citations' as const, data: { citations: [] } }
      yield { type: 'done' as const, data: { conversation_id: 'conversation-1', message_id: 'm1' } }
    })

    const { result } = renderHook(() => useChat(), { wrapper: QueryWrapper })
    await act(async () => { await result.current.sendMessage('Question') })
    await waitFor(() => expect(result.current.messages.some((message) => message.content === 'Final')).toBe(true))
    expect(result.current.messages.find((message) => message.role === 'user')?.unsaved).toBe(false)
    expect(conversationsAPI.get).not.toHaveBeenCalled()

    act(() => useConversationStore.getState().setActiveConversation('conversation-2'))
    await waitFor(() => expect(conversationsAPI.get).toHaveBeenCalledWith('conversation-2'))
    await waitFor(() => expect(result.current.messages[0]?.content).toBe('Saved conversation-2'))

    act(() => useConversationStore.getState().setActiveConversation('conversation-1'))
    await waitFor(() => expect(conversationsAPI.get).toHaveBeenCalledWith('conversation-1'))
  })

  it('marks a stopped prompt and partial answer as unsaved before done', async () => {
    const conversation = {
      id: 'conversation-1', user_id: 'user-1', title: null, source: 'web',
      status: 'active', created_at: '', updated_at: '', messages: [],
    }
    useConversationStore.setState({ activeConversationId: conversation.id })
    vi.mocked(conversationsAPI.get).mockResolvedValue(conversation)
    vi.mocked(chatAPI.streamMessage).mockImplementation((_message, _conversationId, signal) => (
      async function* () {
        yield { type: 'token' as const, data: { text: 'Draft' } }
        await new Promise<void>((resolve) => {
          if (signal?.aborted) resolve()
          else signal?.addEventListener('abort', () => resolve(), { once: true })
        })
      }
    )())

    const { result } = renderHook(() => useChat(), { wrapper: QueryWrapper })
    await waitFor(() => expect(conversationsAPI.get).toHaveBeenCalledWith(conversation.id))
    act(() => { void result.current.sendMessage('Question') })
    await waitFor(() => expect(result.current.messages.some((message) => message.content === 'Draft')).toBe(true))

    act(() => result.current.stopGenerating())
    await waitFor(() => expect(result.current.messages.find((message) => message.role === 'assistant')?.streamingState).toBe('stopped'))
    expect(result.current.messages.find((message) => message.role === 'user')?.unsaved).toBe(true)
    expect(result.current.messages.find((message) => message.role === 'assistant')).toMatchObject({
      content: 'Draft', streamingState: 'stopped', sources: undefined,
    })
  })

  it('keeps the error and retries the first question when creating the conversation failed', async () => {
    const conversation = {
      id: 'conversation-1', user_id: 'user-1', title: null, source: 'web',
      status: 'active', created_at: '', updated_at: '',
    }
    vi.mocked(conversationsAPI.create)
      .mockRejectedValueOnce(new Error('Server busy'))
      .mockResolvedValueOnce(conversation)
    vi.mocked(chatAPI.streamMessage).mockImplementation(async function* () {
      yield { type: 'token' as const, data: { text: 'OK' } }
      yield { type: 'done' as const, data: { conversation_id: 'conversation-1', message_id: 'm1' } }
    })

    const { result } = renderHook(() => useChat(), { wrapper: QueryWrapper })
    await act(async () => { await result.current.sendMessage('Question') })

    expect(result.current.error).toBe('Server busy')
    expect(result.current.isRetryable).toBe(true)
    expect(result.current.messages).toEqual([])

    await act(async () => { result.current.retryMessage() })
    await waitFor(() => expect(result.current.messages.some((message) => message.content === 'OK')).toBe(true))
    expect(chatAPI.streamMessage).toHaveBeenCalledWith('Question', 'conversation-1', expect.anything(), expect.objectContaining({ client_turn_id: expect.any(String) }))
    expect(result.current.isRetryable).toBe(false)
  })
})

it('replays the same selection and request key after the stream loses its acknowledgement', async () => {
  const conversation = {
    id: 'conversation-1', user_id: 'user-1', title: null, source: 'web',
    status: 'active', created_at: '', updated_at: '', messages: [],
  }
  useConversationStore.setState({ activeConversationId: conversation.id })
  vi.mocked(conversationsAPI.get).mockResolvedValue(conversation)
  vi.mocked(chatAPI.streamMessage)
    .mockImplementationOnce(async function* () {
      yield { type: 'status', data: { stage: 'generating' } }
    })
    .mockImplementationOnce(async function* () {
      yield { type: 'token', data: { text: 'Saved graph' } }
      yield { type: 'done', data: { conversation_id: 'conversation-1', message_id: 'saved' } }
    })
  const selection = {
    document_ids: ['selected'],
    diagram_parent: { message_id: 'original', version_id: 'parent' },
  }

  const { result } = renderHook(() => useChat(), { wrapper: QueryWrapper })
  await waitFor(() => expect(conversationsAPI.get).toHaveBeenCalled())
  await act(async () => { await result.current.sendMessage('Sửa sơ đồ', selection) })
  expect(result.current.isRetryable).toBe(true)
  const first = vi.mocked(chatAPI.streamMessage).mock.calls[0][3]
  expect(first).toMatchObject(selection)
  await act(async () => { result.current.retryMessage() })
  await waitFor(() => expect(result.current.messages.find((message) => message.id === 'saved')?.content).toBe('Saved graph'))
  expect(vi.mocked(chatAPI.streamMessage).mock.calls[1][3]).toEqual(first)
  expect(result.current.messages).toHaveLength(2)
})
