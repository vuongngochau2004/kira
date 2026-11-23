import { describe, expect, it } from 'vitest'
import type { Document } from '@/features/documents/api'
import { documentTracking } from '@/features/documents/tracking'

const doc = (status: string, extra: Partial<Document> = {}) =>
  ({ id: 'd1', filename: 'a.pdf', status, created_at: '2026-11-23T07:00:00', updated_at: '2026-11-23T08:00:00', ...extra }) as Document

const now = Date.UTC(2026, 10, 23, 8, 1)

describe('documentTracking', () => {
  it('maps each status to its steps', () => {
    expect(documentTracking(doc('processing'), undefined, now).steps.map((s) => s.state)).toEqual(['done', 'active', 'pending'])
    expect(documentTracking(doc('completed'), undefined, now).steps.map((s) => s.state)).toEqual(['done', 'done', 'done'])
    expect(documentTracking(doc('anything'), now - 5000, now).steps[0].state).toBe('active')
  })

  it('times the upload or the current stage, not the life of the document', () => {
    expect(documentTracking(doc('processing'), undefined, now).elapsedSeconds).toBe(60)
    expect(documentTracking(doc('anything'), now - 5000, now).elapsedSeconds).toBe(5)
    const failed = documentTracking(doc('failed', { error_message: 'cần OCR' }), undefined, now)
    expect(failed.label).toBe('cần OCR')
    expect(failed.elapsedSeconds).toBe(0)
  })
})
