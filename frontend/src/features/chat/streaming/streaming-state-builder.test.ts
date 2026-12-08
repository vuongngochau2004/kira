import { describe, expect, it } from 'vitest'
import { createStreamingStateBuilder, ensureFlatSources } from '@/features/chat/streaming'

const CITATION = {
  number: 2, chunk_id: 'p7', document_id: 'doc-1', filename: 'quy-che.pdf', chunk_index: 7,
  page_start: 3, page_end: 4, heading_path: ['Chương II', 'Điều 5'], text: 'Thời hạn 3 ngày.', score: 0.9,
}

describe('StreamingStateBuilder', () => {
  it('follows each tool call from running to its result', () => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('step', { index: 0, label: 'Đọc tài liệu', state: 'running' })
    builder.processChunk('step', { index: 0, label: 'Đọc tài liệu', state: 'done', detail: 'a.md · đoạn 1/3' })
    builder.processChunk('step', { index: 1, label: 'Tạo sơ đồ', state: 'running' })

    expect(builder.getState().steps).toEqual([
      { label: 'Đọc tài liệu', state: 'done', detail: 'a.md · đoạn 1/3' },
      { label: 'Tạo sơ đồ', state: 'running', detail: '' },
    ])
  })

  it('accumulates tokens, takes citations and finalizes on done', () => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('status', { stage: 'searching' })
    expect(builder.getState().status).toBe('retrieving')
    builder.processChunk('status', { stage: 'generating' })
    builder.processChunk('token', { text: 'Ba ngày ' })
    builder.processChunk('token', { text: '[2].' })
    builder.processChunk('citations', { citations: [CITATION] })
    expect(builder.getState()).toMatchObject({ content: 'Ba ngày [2].', finalized: false, status: 'generating' })

    builder.processChunk('done', { conversation_id: 'c1', message_id: 'm1' })

    expect(builder.getState()).toMatchObject({ finalized: true, status: 'complete' })
    expect(builder.getState().sources).toHaveLength(1)
  })

  it('keeps a stopped partial answer local, unsaved and without sources', () => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('token', { text: 'Một phần' })
    builder.processChunk('parts', {
      version: 1, parts: [{ plugin: 'weather', status: 'success', text: 'Một phần', attribution: 'Nguồn A' }],
    })
    builder.processChunk('citations', { citations: [CITATION] })
    builder.stop()
    builder.processChunk('done', {})

    expect(builder.getState()).toMatchObject({
      content: 'Một phần', finalized: false, status: 'stopped', sources: [],
    })
    expect(builder.getState().parts).toBeUndefined()
  })

  it.each([
    { version: 2, parts: [{ plugin: 'weather', status: 'success', text: 'Bản tin' }] },
    { version: 1, parts: [{ plugin: 'weather', status: 'other', text: 'Bản tin' }] },
    { version: 1, parts: [{ plugin: 'weather', status: 'success', text: 'Bản tin khác' }] },
    { version: 1, parts: 'Bản tin' },
  ])('preserves the readable answer when metadata cannot describe it', (snapshot) => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('parts', snapshot)
    builder.processChunk('token', { text: 'Bản tin' })
    builder.processChunk('done', {})
    expect(builder.getState().parts).toBeUndefined()
    expect(builder.getState().content).toBe('Bản tin')
  })

  it('records the error message and drops sources on error', () => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('token', { text: 'Một phần' })
    builder.processChunk('error', { message: 'Không thể tạo câu trả lời' })

    expect(builder.getState()).toMatchObject({
      status: 'error', error: 'Không thể tạo câu trả lời', finalized: false, sources: [],
    })
  })

  it('ignores unknown event types', () => {
    const builder = createStreamingStateBuilder()
    builder.processChunk('content_replace', { text: 'legacy' })

    expect(builder.getState().content).toBe('')
  })
})

describe('ensureFlatSources', () => {
  it('keeps the citation number, pages and heading path', () => {
    const [source] = ensureFlatSources([CITATION]) ?? []

    expect(source).toMatchObject({
      id: 'p7', chunk_id: 'p7', number: 2, title: 'quy-che.pdf', content: 'Thời hạn 3 ngày.',
      page_number: 3, page_end: 4, heading_path: ['Chương II', 'Điều 5'], document_id: 'doc-1',
    })
  })
})
