'use client'

import { Activity } from 'lucide-react'
import type { Document } from '@/features/documents/api'
import { parseDocumentTime } from '@/features/documents/file-types'
import { cn } from '@/lib/utils'

function Stat({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return (
    <div className="rounded-lg border bg-background px-3 py-2">
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className={cn('mt-1 text-lg font-semibold', tone)}>{value}</p>
    </div>
  )
}

/** Counts of documents per state; the in-flight panel only appears while something needs attention. */
export function ProcessingOverview({ documents, uploadingCount }: { documents: Document[]; uploadingCount: number }) {
  const count = (status: Document['status']) => documents.filter((doc) => doc.status === status).length
  const processing = count('processing')
  const failed = count('failed')
  const cancelled = count('cancelled')
  const indexedChunks = documents.reduce((total, doc) => total + (doc.chunk_count ?? 0), 0)
  const showActivity = documents.length > 0 && (uploadingCount + processing > 0 || failed > 0 || cancelled > 0)
  const latest = documents
    .map((doc) => parseDocumentTime(doc.updated_at || doc.created_at))
    .filter((time): time is number => time !== null)
    .sort((a, b) => b - a)[0]

  return (
    <div className="p-6">
      <div className="flex items-center gap-2">
        <Activity className="h-4 w-4 text-primary" />
        <h2 className="text-sm font-semibold">Tiến trình xử lý</h2>
      </div>

      {showActivity ? (
        <div className="mt-3 space-y-4">
          <p className="text-xs text-muted-foreground">
            Bạn có thể rời trang này; hệ thống vẫn tiếp tục xử lý tài liệu.
            {latest
              ? ` Cập nhật gần nhất: ${new Date(latest).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })}.`
              : ''}
          </p>
          <div className="grid grid-cols-2 gap-2">
            <Stat label="Đang tải" value={uploadingCount} tone="text-sky-600 dark:text-sky-400" />
            <Stat label="Đang xử lý" value={processing} tone="text-amber-600 dark:text-amber-400" />
            <Stat label="Lỗi" value={failed} tone="text-rose-600 dark:text-rose-400" />
            <Stat label="Đã dừng" value={cancelled} tone="text-zinc-600 dark:text-zinc-400" />
          </div>
        </div>
      ) : (
        <div className="mt-3 rounded-lg border bg-muted/20 px-3 py-3">
          <p className="text-xs text-muted-foreground">
            {documents.length === 0 ? 'Chưa có tài liệu nào đang xử lý.' : 'Không có tài liệu nào đang xử lý.'}
          </p>
        </div>
      )}

      {documents.length > 0 && (
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Stat label="Sẵn sàng" value={count('completed')} tone="text-emerald-600 dark:text-emerald-400" />
          <Stat label="Đã lập chỉ mục" value={indexedChunks} />
        </div>
      )}
    </div>
  )
}
