import { describe, expect, it } from 'vitest'
import { linkCitations } from '@/features/chat/components/StreamingText'
import type { SourceChunk } from '@/features/chat/streaming'

const sources = [1, 2, 3].map((number) => ({ id: `c${number}`, number, content: '', score: 1 })) as SourceChunk[]

describe('linkCitations', () => {
  it('links single and grouped markers and drops numbers without a source', () => {
    expect(linkCitations('Theo quy định [1, 3] và [2].', sources)).toBe(
      'Theo quy định [1](#source-1)[3](#source-3) và [2](#source-2).'
    )
    expect(linkCitations('Sai [7] và [2, 9]', sources)).toBe('Sai  và [2](#source-2)')
  })
})
