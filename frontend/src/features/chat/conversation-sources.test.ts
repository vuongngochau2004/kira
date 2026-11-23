import { describe, expect, it } from 'vitest'
import { latestAnswerSources } from '@/features/chat/conversation-sources'
import type { Message } from '@/features/chat/types'

const source = (id: string) => ({ id, chunk_id: id, content: id, score: 1 })
const answer = (id: string, ids: string[], extra: Partial<Message> = {}): Message => ({
  id, role: 'assistant', content: '', timestamp: new Date(0), sources: ids.map(source), ...extra,
})

describe('latestAnswerSources', () => {
  it('takes the last saved answer and skips streaming or unsaved ones', () => {
    const messages = [
      answer('a1', ['c1', 'c2']),
      answer('a2', ['c3']),
      answer('a3', ['c4'], { isStreaming: true }),
      answer('a4', ['c5'], { unsaved: true }),
    ]
    expect(latestAnswerSources(messages).map((s) => s.id)).toEqual(['c3'])
    expect(latestAnswerSources([])).toEqual([])
  })
})
