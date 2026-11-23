"use client"

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { documentsAPI } from '@/features/documents/api'
import { cn } from '@/lib/utils'
import { Download, ExternalLink } from "lucide-react"

interface DocumentPreviewDialogProps {
  documentId: string | null
  filename: string
  isOpen: boolean
  onClose: () => void
}

export function DocumentPreviewDialog({
  documentId,
  filename,
  isOpen,
  onClose,
}: DocumentPreviewDialogProps) {
  if (!documentId || !isOpen) return null

  const downloadUrl = documentsAPI.getDownloadUrl(documentId)
  const lower = filename.toLowerCase()
  const inline = lower.endsWith(".pdf") || lower.endsWith(".txt")

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className={cn(
          "flex h-[88vh] w-[95vw] max-w-5xl flex-col gap-0 overflow-hidden rounded-xl p-0 shadow-2xl sm:max-w-5xl"
        )}
      >
        <DialogHeader className="flex h-11 shrink-0 flex-row items-center justify-between gap-3 border-b px-4">
          <DialogTitle className="min-w-0 truncate text-[13px] font-medium">{filename}</DialogTitle>
          <div className="flex shrink-0 items-center gap-1 pr-8">
            <a href={downloadUrl} target="_blank" rel="noopener noreferrer" aria-label="Mở trong tab mới" title="Mở trong tab mới" className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
              <ExternalLink className="size-4" aria-hidden="true" />
            </a>
            <a href={downloadUrl} download aria-label="Tải về" title="Tải về" className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
              <Download className="size-4" aria-hidden="true" />
            </a>
          </div>
        </DialogHeader>

        {/* Dynamic File Viewer Body */}
        <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-muted">
          {inline ? (
            // The browser's own viewer: scrolling, zoom, print and find
            <iframe src={downloadUrl} className="w-full h-full border-0 bg-background" title={filename} />
          ) : (
            <div className="p-8 text-center">
              <p className="text-[13px] text-muted-foreground">Định dạng file không hỗ trợ xem trực tuyến.</p>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
