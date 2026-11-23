'use client'

import { XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FileTypeIcon } from '@/features/documents/components/FileTypeIcon'
import { TrackingProgress } from '@/features/documents/components/TrackingProgress'
import { formatElapsedTime, formatFileSize } from '@/features/documents/file-types'
import type { ActiveUpload } from '@/features/documents/hooks/use-documents-upload'

const STEPS = [
  { label: 'Tải lên', state: 'active' as const },
  { label: 'Đọc nội dung', state: 'pending' as const },
  { label: 'Sẵn sàng tra cứu', state: 'pending' as const },
]

/** A file still being sent to the server (no document row yet). */
export function UploadingRow({ upload, now, onCancel }: { upload: ActiveUpload; now: number; onCancel: () => void }) {
  const elapsed = Math.max(0, (now - upload.started_at) / 1000)
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-sky-500/20 bg-sky-500/5 p-3 transition-all">
      <div className="flex items-center gap-3">
        <FileTypeIcon fileType={upload.file_type} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground">{upload.filename}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
            <span>{formatFileSize(upload.file_size)}</span>
            <span className="text-[10px] opacity-40">•</span>
            <span>Đang tải lên {formatElapsedTime(elapsed)}</span>
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="shrink-0 gap-1.5 text-sky-700 hover:bg-sky-500/10 hover:text-sky-800 dark:text-sky-300 dark:hover:text-sky-200"
          onClick={onCancel}
        >
          <XCircle className="h-4 w-4" />
          Dừng
        </Button>
      </div>
      <TrackingProgress
        label="Đang tải file lên máy chủ"
        tone="text-sky-600 dark:text-sky-400"
        steps={STEPS}
        bar="w-1/3 animate-pulse bg-sky-500"
        note="Có thể dừng"
      />
    </div>
  )
}
