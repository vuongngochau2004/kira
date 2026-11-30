'use client'

import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, ExternalLink, X } from 'lucide-react'
import { IconButton } from '@/components/ui/icon-button'
import { StreamingText } from '@/features/chat/components/StreamingText'
import type { PanelDocument } from '@/features/chat/stores/sources-store'
import { documentsAPI } from '@/features/documents/api'
import { ApiError } from '@/lib/api/http'

const READING_RETRY_MS = 2000
const link = 'flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground'

/** The parsed text of a file the browser cannot show (DOCX, Markdown); waits while it is still being read. */
function ParsedText({ id }: { id: string }) {
  const text = useQuery({
    queryKey: ['document-text', id],
    queryFn: () => documentsAPI.getText(id),
    retry: (count, error) => error instanceof ApiError && error.status === 409 && count < 60,
    retryDelay: READING_RETRY_MS,
  })
  if (text.isPending) {
    const reading = text.failureReason instanceof ApiError && text.failureReason.status === 409
    return <p role="status" className="p-6 text-center text-[13px] text-muted-foreground">{reading ? 'Đang đọc tài liệu…' : 'Đang tải…'}</p>
  }
  if (text.isError) return <p role="alert" className="p-6 text-center text-[13px] text-destructive">Không hiển thị được tài liệu: {text.error.message}</p>
  if (!text.data.markdown.trim()) return <p className="p-6 text-center text-[13px] text-muted-foreground">Tài liệu không có nội dung đọc được.</p>
  return <StreamingText content={text.data.markdown} className="px-5 py-4 text-[14px] leading-relaxed" />
}

interface DocumentViewProps {
  document: PanelDocument
  /** Back to the source list; absent when there are no sources */
  onBack?: () => void
  onClose: () => void
}

/** One file shown whole in the side panel: PDF and text in the browser's viewer, other types as parsed text. */
export function DocumentView({ document, onBack, onClose }: DocumentViewProps) {
  const url = documentsAPI.getDownloadUrl(document.id)
  const inline = ['pdf', 'txt'].includes(document.file_type.toLowerCase())
  return (
    <section aria-label={`Tài liệu ${document.filename}`} className="flex h-full min-w-0 flex-col bg-sidebar">
      <div className="flex h-11 shrink-0 items-center gap-1 border-b pl-2 pr-2">
        {onBack && (
          <IconButton label="Quay lại danh sách nguồn" onClick={onBack}>
            <ArrowLeft aria-hidden="true" />
          </IconButton>
        )}
        <h2 className="min-w-0 flex-1 truncate pl-2 text-[13px] font-medium" title={document.filename}>{document.filename}</h2>
        <a href={url} target="_blank" rel="noopener noreferrer" aria-label="Mở trong tab mới" title="Mở trong tab mới" className={link}>
          <ExternalLink className="size-4" aria-hidden="true" />
        </a>
        <a href={url} download={document.filename} aria-label="Tải về" title="Tải về" className={link}>
          <Download className="size-4" aria-hidden="true" />
        </a>
        <IconButton label="Đóng panel" onClick={onClose}>
          <X aria-hidden="true" />
        </IconButton>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-background">
        {inline ? (
          <iframe src={url} title={document.filename} className="h-full w-full border-0" />
        ) : (
          <ParsedText id={document.id} />
        )}
      </div>
    </section>
  )
}
