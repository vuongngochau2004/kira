import { describe, expect, it } from 'vitest'
import type { Document } from '@/features/documents/api'
import { documentTracking } from '@/features/documents/tracking'

const doc = (status: string, extra: Partial<Document> = {}) =>
  ({ id: 'd1', filename: 'a.pdf', status, created_at: '2026-11-23T08:00:00', ...extra }) as Document

const times = { now: Date.UTC(2026, 10, 23, 8, 1), activeUploadStarts: {}, documentStarts: {} }

describe('documentTracking', () => {
  it('maps each status to its steps', () => {
    expect(documentTracking(doc('processing'), false, times).steps.map((s) => s.state)).toEqual(['done', 'active', 'pending'])
    expect(documentTracking(doc('completed'), false, times).steps.map((s) => s.state)).toEqual(['done', 'done', 'done'])
    expect(documentTracking(doc('anything'), true, times).steps[0].state).toBe('active')
  })

  it('shows the error of a failed document and the time since it was created', () => {
    const tracking = documentTracking(doc('failed', { error_message: 'cần OCR' }), false, times)
    expect(tracking.label).toBe('cần OCR')
    expect(tracking.elapsedSeconds).toBe(60)
  })
})
