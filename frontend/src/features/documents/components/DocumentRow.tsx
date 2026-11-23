'use client'

import { CheckCircle2, Clock3, Download, Eye, Layers3, Loader2, Trash2, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Document } from '@/features/documents/api'
import { DocumentPagesDetail } from '@/features/documents/components/DocumentPagesDetail'
import { FileTypeIcon } from '@/features/documents/components/FileTypeIcon'
import { ReprocessButton } from '@/features/documents/components/ReprocessButton'
import { TrackingProgress } from '@/features/documents/components/TrackingProgress'
import { formatElapsedTime, formatFileSize, opensAsDownload } from '@/features/documents/file-types'
import { canReprocess, pageSummary, processingLabel } from '@/features/documents/status'
import type { DocumentTracking } from '@/features/documents/tracking'
import { cn } from '@/lib/utils'

const BAR: Record<string, { bar: string; track?: string }> = {
  uploading: { bar: 'w-1/3 animate-pulse bg-sky-500' },
  processing: { bar: 'w-2/3 animate-pulse bg-amber-500' },
  failed: { bar: 'w-full bg-rose-500', track: 'bg-rose-500/15' },
  cancelled: { bar: 'w-full bg-zinc-500', track: 'bg-zinc-500/15' },
}

interface DocumentRowProps {
  doc: Document
  uploading: boolean
  tracking: DocumentTracking
  uploadDuration?: number
  onOpen: () => void
  onCancel: () => void
  onDelete: () => void
  onReprocessed: () => void
}

function Separator() {
  return <span className="text-[10px] opacity-40">•</span>
}

function StatusBadge({ doc, uploading, tracking }: Pick<DocumentRowProps, 'doc' | 'uploading' | 'tracking'>) {
  if (uploading || doc.status === 'uploading' || doc.status === 'processing') {
    return (
      <span className={cn('flex items-center gap-1.5 text-xs font-medium', tracking.tone)}>
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        {uploading ? 'Đang tải' : processingLabel(doc)}
        {tracking.elapsedSeconds ? ` (${formatElapsedTime(tracking.elapsedSeconds)})` : ''}
      </span>
    )
  }
  if (doc.status === 'failed') {
    return (
      <span
        className="cursor-help rounded-full bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-500"
        title={doc.error_message || 'Lỗi xử lý tài liệu'}
      >
        Thất bại
      </span>
    )
  }
  const [Icon, label, tone] =
    doc.status === 'cancelled'
      ? [XCircle, 'Đã dừng', 'text-zinc-600 dark:text-zinc-400']
      : doc.status === 'completed'
        ? [CheckCircle2, 'Sẵn sàng', 'text-emerald-600 dark:text-emerald-400']
        : [Clock3, 'Chờ xử lý', 'text-muted-foreground']
  return (
    <span className={cn('flex items-center gap-1.5 text-xs font-medium', tone)}>
      <Icon className="h-3.5 w-3.5" />
      {label}
    </span>
  )
}

/** One document of the library with its state, actions and processing progress. */
export function DocumentRow({ doc, uploading, tracking, uploadDuration, onOpen, onCancel, onDelete, onReprocessed }: DocumentRowProps) {
  const busy = doc.status === 'uploading' || doc.status === 'processing'
  const openable = doc.status === 'completed' && !uploading
  const openLabel = `${opensAsDownload(doc.file_type) ? 'Tải xuống' : 'Xem'} ${doc.filename}`
  const progress = BAR[uploading ? 'uploading' : doc.status]
  const pages = pageSummary(doc)

  return (
    <div
      className={cn(
        'group flex select-none flex-col gap-3 rounded-lg border p-3 transition-all',
        uploading && 'border-primary/20 bg-primary/5',
        !uploading && doc.status === 'completed' && 'border-border hover:border-primary/20 hover:bg-muted/50',
        !uploading && doc.status !== 'completed' && 'border-border bg-muted/10 opacity-70'
      )}
    >
      <div className="flex items-center gap-3">
        <FileTypeIcon fileType={doc.file_type} />

        <div className="min-w-0 flex-1">
          {openable ? (
            <button
              type="button"
              onClick={onOpen}
              aria-label={openLabel}
              className="block max-w-full truncate text-left text-sm font-medium text-foreground hover:text-primary focus-visible:outline-2 focus-visible:outline-primary"
            >
              {doc.filename}
            </button>
          ) : (
            <p className="truncate text-sm font-medium text-foreground">{doc.filename}</p>
          )}
          <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
            <span>{formatFileSize(doc.file_size)}</span>
            {doc.chunk_count ? (
              <>
                <Separator />
                <span className="inline-flex items-center gap-1">
                  <Layers3 className="h-3 w-3" />
                  {doc.chunk_count} đoạn đã lập chỉ mục
                </span>
              </>
            ) : null}
            {pages && (
              <>
                <Separator />
                <span>{pages}</span>
              </>
            )}
            {uploadDuration !== undefined && (
              <>
                <Separator />
                <span>Hoàn tất sau {uploadDuration.toFixed(1)}s</span>
              </>
            )}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <StatusBadge doc={doc} uploading={uploading} tracking={tracking} />

          {openable && (
            <button
              type="button"
              onClick={onOpen}
              aria-label={openLabel}
              className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary"
            >
              {opensAsDownload(doc.file_type) ? <Download className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          )}

          {busy && (
            <Button
              variant="ghost"
              size="sm"
              className={cn(
                'h-8 shrink-0 gap-1.5',
                doc.status === 'uploading'
                  ? 'text-sky-700 hover:bg-sky-500/10 hover:text-sky-800 dark:text-sky-300 dark:hover:text-sky-200'
                  : 'text-amber-700 hover:bg-amber-500/10 hover:text-amber-800 dark:text-amber-300 dark:hover:text-amber-200'
              )}
              onClick={onCancel}
            >
              <XCircle className="h-4 w-4" />
              Dừng
            </Button>
          )}

          {!uploading && canReprocess(doc) && (
            <ReprocessButton documentId={doc.id} filename={doc.filename} onQueued={onReprocessed} />
          )}

          {!uploading && !busy && (
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Xoá ${doc.filename}`}
              className="relative z-10 h-8 w-8 shrink-0 rounded-lg text-muted-foreground opacity-100 transition-all hover:bg-destructive/10 hover:text-destructive md:opacity-0 md:group-hover:opacity-100"
              onClick={onDelete}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>

      {!uploading && doc.page_count ? <DocumentPagesDetail documentId={doc.id} /> : null}

      {progress && (
        <TrackingProgress
          label={tracking.label}
          tone={tracking.tone}
          steps={tracking.steps}
          bar={progress.bar}
          track={progress.track}
          elapsedSeconds={tracking.elapsedSeconds}
        />
      )}
    </div>
  )
}
