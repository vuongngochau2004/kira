import { describe, expect, it } from 'vitest'
import { formatElapsed, relativeTime } from '@/lib/format-time'

const now = new Date(2026, 10, 24, 15, 0, 0).getTime()

describe('relativeTime', () => {
  it('reads like a person would say it', () => {
    expect(relativeTime(now - 20_000, now)).toBe('vừa xong')
    expect(relativeTime(now - 5 * 60_000, now)).toBe('5 phút trước')
    expect(relativeTime(new Date(2026, 10, 24, 9, 7).getTime(), now)).toMatch(/09:07/)
    expect(relativeTime(new Date(2026, 10, 23, 22, 0).getTime(), now)).toBe('hôm qua')
    expect(relativeTime(new Date(2026, 10, 3, 8, 0).getTime(), now)).toMatch(/03\/11\/2026/)
  })
})

describe('formatElapsed', () => {
  it('shows seconds, then minutes and padded seconds', () => {
    expect(formatElapsed(42.9)).toBe('42s')
    expect(formatElapsed(185)).toBe('3m 05s')
  })
})
