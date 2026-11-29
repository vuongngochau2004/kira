import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ConversationPage from './page'
import { useAuthStore } from '@/features/auth/store'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import { QueryWrapper } from '@/test/query-wrapper'

const conversationId = 'f3049df0-9553-42b6-89cc-a265d01629de'
vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams({ id: conversationId }),
}))

const parts = [
  { plugin: 'documents', status: 'success', text: 'Được hoàn tiền vé tàu [2].' },
  { plugin: 'weather', status: 'unavailable', text: 'Chưa lấy được dự báo cho Oslo.' },
  { plugin: 'transit', status: 'success', format: 'text', text: 'Tuyến E. ![map](https://example.invalid/map.png) [shelf](#source-2)', attribution: 'Bản tin ngày 27/11/2026' },
]
const content = parts.map((part) => part.text).join('\n\n')
const citation = {
  number: 2, chunk_id: 'c7', document_id: 'policy', filename: 'quy-che.pdf',
  page_start: 7, boxes: [{ page: 7, bbox: [1, 2, 3, 4] }],
}
const legacy = { id: 'previous', role: 'assistant', content: 'Trao đổi trước đây', metadata: {} }
const mountPage = () => render(<QueryWrapper><ConversationPage /></QueryWrapper>)

beforeEach(() => {
  useAuthStore.setState({ isAuthenticated: true })
  vi.stubGlobal('CSS', { escape: (value: string) => value })
  Object.defineProperty(HTMLElement.prototype, 'scrollTo', { configurable: true, value: vi.fn() })
})

afterEach(() => {
  useAuthStore.setState({ isAuthenticated: false })
  useConversationStore.setState({ activeConversationId: null })
  useSourcesStore.getState().reset()
  vi.unstubAllGlobals()
})

it('shows tool progress and the same cited, partially successful answer live and on reopen', async () => {
  const encoder = new TextEncoder()
  let stream!: ReadableStreamDefaultController<Uint8Array>
  let reopened = false
  const fetchMock = vi.fn(async (url: string) => {
    if (url.endsWith('/chat/stream')) {
      return new Response(new ReadableStream({ start(controller) { stream = controller } }))
    }
    if (url.endsWith(conversationId)) {
      const saved = { id: 'answer', role: 'assistant', content, sources: [citation], metadata: { parts_version: 1, parts } }
      return Response.json({ messages: reopened ? [legacy, saved] : [legacy] })
    }
    return Response.json({ total: 0, items: [] })
  })
  vi.stubGlobal('fetch', fetchMock)
  const send = (type: string, data: unknown) =>
    stream.enqueue(encoder.encode(`data: ${JSON.stringify({ type, data })}\n\n`))

  const page = mountPage()
  await screen.findByText(legacy.content)
  fireEvent.change(screen.getByRole('textbox', { name: 'Câu hỏi' }), { target: { value: 'Công tác Oslo thì sao?' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi câu hỏi' }))
  await act(async () => { send('status', { stage: 'tool', label: 'Đang tra cứu dự báo…' }) })
  expect(screen.getByRole('status')).toHaveTextContent('Đang tra cứu dự báo…')

  await act(async () => {
    send('token', { text: content })
    send('parts', { version: 1, parts })
    send('parts', { version: 1, parts })
    send('citations', { citations: [citation] })
    send('done', { conversation_id: conversationId, message_id: 'answer' })
    stream.close()
  })
  const assertAnswer = () => {
    expect(screen.getAllByText(parts[1].text)).toHaveLength(1)
    expect(screen.getByText('Tạm thời không khả dụng')).toBeVisible()
    expect(screen.getByText(parts[2].attribution!)).toBeVisible()
    expect(screen.getByText(parts[2].text)).toBeVisible()
    expect(screen.queryByRole('img', { name: 'map' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'shelf' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Xem nguồn 2' }))
    expect(useSourcesStore.getState()).toMatchObject({
      isOpen: true, activeSourceId: 'c7', sources: [{ page: 7, boxes: citation.boxes }],
    })
  }
  assertAnswer()

  page.unmount()
  useSourcesStore.getState().reset()
  reopened = true
  mountPage()
  await screen.findByText(legacy.content)
  assertAnswer()
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/chat/stream'))).toHaveLength(1)
})

it('keeps a remote result as plain text if the user stops before the parts arrive', async () => {
  let stream!: ReadableStreamDefaultController<Uint8Array>
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.endsWith('/chat/stream')) {
      return new Response(new ReadableStream({ start(controller) { stream = controller } }))
    }
    if (url.endsWith(conversationId)) return Response.json({ messages: [legacy] })
    return Response.json({ total: 0, items: [] })
  }))
  mountPage()
  await screen.findByText(legacy.content)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Tra tuyến tàu' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi câu hỏi' }))
  await act(async () => {
    const event = { type: 'token', data: { text: parts[2].text } }
    stream.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`))
  })
  fireEvent.click(screen.getByRole('button', { name: 'Dừng trả lời' }))
  expect(await screen.findByText('Đã dừng. Bản nháp chưa được lưu.')).toBeVisible()
  expect(screen.getByText(parts[2].text)).toBeVisible()
  expect(screen.queryByRole('img', { name: 'map' })).toBeNull()
  stream.close()
})

it.each([
  ['confirm', 'Xác nhận thực hiện', 'confirmed', 'Đã xác nhận'],
  ['cancel', 'Hủy bản nháp', 'cancelled', 'Đã hủy'],
])('applies %s only to the saved preview and retains the decision on reopen', async (decision, button, finalState, label) => {
  const args = { recipients: ['recipient@example.test'], scheduled: '2026-12-01T09:00:00+07:00', body: 'Họp nhóm\nTầng 2' }
  const draft = {
    operation_id: 'be4a4789-b7dd-46e6-a107-370f3b105adf', expires_at: '2099-01-01T00:00:00Z', arguments: args, state: 'pending',
  }
  const part = { plugin: 'fake_invitation', status: 'success', text: 'Bản nháp lời mời', action: draft }
  const answer = { id: 'b608b5d3-1a04-44f8-bee2-0dad09900773', role: 'assistant', content: part.text, metadata: { parts_version: 1, parts: [part] } }
  const api = '/api/v1/chat/conversations/'
  const target = `${api}${conversationId}/messages/${answer.id}/actions/${draft.operation_id}/${decision}`
  let saved = false
  let stream!: ReadableStreamDefaultController<Uint8Array>
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/chat/stream')) {
      return new Response(new ReadableStream({ start(controller) { stream = controller } }))
    }
    if (url === target) {
      expect(init?.method).toBe('POST')
      expect(JSON.parse(String(init?.body))).toEqual({ arguments: args })
      draft.state = finalState
      return Response.json(draft)
    }
    if (url === api + conversationId) return Response.json({ messages: saved ? [answer] : [legacy] })
    return Response.json({ total: 0, items: [] })
  })
  vi.stubGlobal('fetch', fetchMock)

  const page = mountPage()
  await screen.findByText(legacy.content)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Soạn lời mời thử nghiệm.' } })
  fireEvent.click(screen.getByRole('button', { name: 'Gửi câu hỏi' }))
  const send = (type: string, data: unknown) =>
    stream.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ type, data })}\n\n`))
  await act(async () => {
    send('token', { text: part.text })
    send('parts', { version: 1, parts: [part] })
  })
  expect(screen.queryByRole('button', { name: button })).toBeNull()
  await act(async () => {
    saved = true
    send('done', { conversation_id: conversationId, message_id: answer.id })
    stream.close()
  })
  expect(screen.getByText(/recipient@example\.test/)).toBeVisible()
  expect(screen.getByText(args.scheduled)).toBeVisible()
  expect(screen.getByText('Họp nhóm Tầng 2')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: button }))
  expect(await screen.findByText(label)).toBeVisible()
  expect(fetchMock.mock.calls.filter(([url]) => url === target)).toHaveLength(1)

  page.unmount()
  mountPage()
  expect(await screen.findByText(label)).toBeVisible()
  expect(screen.queryByRole('button', { name: button })).toBeNull()
})
