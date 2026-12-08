'use client'

import { FileText } from 'lucide-react'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import type { Attachment } from '@/features/chat/turn-trace'

/** The files a question was sent with; one click shows the file in the side panel. */
export function MessageAttachments({ attachments }: { attachments: Attachment[] }) {
  const openDocument = useSourcesStore((state) => state.openDocument)
  return (
    <ul aria-label="Tệp đính kèm" className="flex max-w-[85%] flex-wrap justify-end gap-2">
      {attachments.map((file) => (
        <li key={file.id}>
          <button
            type="button"
            onClick={() => openDocument(file)}
            aria-label={`Xem ${file.filename}`}
            className="flex max-w-64 items-center gap-2.5 rounded-xl border bg-card py-2 pl-2.5 pr-3 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
          >
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted">
              <FileText className="size-4 text-muted-foreground" aria-hidden="true" />
            </span>
            <span className="min-w-0">
              <span className="block truncate text-[13px] font-medium" title={file.filename}>{file.filename}</span>
              <span className="block text-[11px] uppercase text-muted-foreground">{file.file_type}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}
