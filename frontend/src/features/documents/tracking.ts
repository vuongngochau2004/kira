/** What the documents page shows about a document's progress through upload, parsing and indexing. */
import type { Document } from '@/features/documents/api'
import { parseDocumentTime } from '@/features/documents/file-types'

export type TrackingStepState = 'done' | 'active' | 'pending' | 'failed'

export interface TrackingStep {
  label: string
  state: TrackingStepState
}

export interface DocumentTracking {
  label: string
  tone: string
  elapsedSeconds: number
  steps: TrackingStep[]
}

const STEP_LABELS = ['Tải lên', 'Đọc nội dung', 'Sẵn sàng tra cứu']

function steps(...states: TrackingStepState[]): TrackingStep[] {
  return STEP_LABELS.map((label, index) => ({ label, state: states[index] }))
}

/**
 * ``uploadStartedAt`` is set while the browser is still sending the file. The elapsed time counts the
 * upload, or the current processing stage (the server touches ``updated_at`` when a stage starts).
 */
export function documentTracking(doc: Document, uploadStartedAt: number | undefined, now: number): DocumentTracking {
  const uploading = uploadStartedAt !== undefined || doc.status === 'uploading'
  const start = uploadStartedAt ?? (doc.status === 'processing' ? parseDocumentTime(doc.updated_at) : null)
  const elapsedSeconds = start ? Math.max(0, (now - start) / 1000) : 0
  const tracking = (label: string, tone: string, trackingSteps: TrackingStep[]) => ({
    label, tone, elapsedSeconds, steps: trackingSteps,
  })

  if (uploading) {
    return tracking('Đang tải file lên máy chủ', 'text-sky-600 dark:text-sky-400', steps('active', 'pending', 'pending'))
  }
  switch (doc.status) {
    case 'processing':
      return tracking(
        'Đang đọc nội dung và lập chỉ mục để có thể tra cứu',
        'text-amber-600 dark:text-amber-400',
        steps('done', 'active', 'pending')
      )
    case 'failed':
      return tracking(
        doc.error_message || 'Xử lý tài liệu thất bại',
        'text-rose-600 dark:text-rose-400',
        steps('done', 'failed', 'pending')
      )
    case 'cancelled':
      return tracking('Đã dừng xử lý theo yêu cầu của bạn', 'text-zinc-600 dark:text-zinc-400', steps('done', 'failed', 'pending'))
    case 'completed':
      return tracking('Sẵn sàng để tra cứu', 'text-emerald-600 dark:text-emerald-400', steps('done', 'done', 'done'))
    default:
      return tracking('Chờ xử lý', 'text-muted-foreground', steps('pending', 'pending', 'pending'))
  }
}
