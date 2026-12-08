import { describe, expect, it } from 'vitest'
import { readAttachments, readSteps, upsertStep } from '@/features/chat/turn-trace'

describe('turn trace', () => {
  it('reads saved steps and attachments, dropping malformed entries', () => {
    expect(readSteps([
      { label: 'Đọc tài liệu', state: 'done', detail: 'a.md · đoạn 1–40/90 · còn tiếp' },
      { label: 'Bad', state: 'exploded' },
    ])).toEqual([{ label: 'Đọc tài liệu', state: 'done', detail: 'a.md · đoạn 1–40/90 · còn tiếp' }])
    expect(readSteps(undefined)).toEqual([])
    expect(readAttachments([{ id: 'd1', filename: 'a.md', file_type: 'md' }, { id: 3 }]))
      .toEqual([{ id: 'd1', filename: 'a.md', file_type: 'md' }])
  })

  it('replaces a running step by index when it finishes', () => {
    const running = upsertStep([], { index: 0, label: 'Đọc tài liệu', state: 'running' })
    const done = upsertStep(running, { index: 0, label: 'Đọc tài liệu', state: 'failed', detail: 'Chưa đọc hết' })
    expect(running).toEqual([{ label: 'Đọc tài liệu', state: 'running', detail: '' }])
    expect(done).toEqual([{ label: 'Đọc tài liệu', state: 'failed', detail: 'Chưa đọc hết' }])
    expect(upsertStep(done, { index: 'x' })).toBe(done)
  })
})
