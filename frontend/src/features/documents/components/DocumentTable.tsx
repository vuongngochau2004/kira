'use client'

import { useState } from 'react'
import { FileText, Folder } from 'lucide-react'
import type { Document } from '@/features/documents/api'
import { DocumentActions, type DocumentActionHandlers } from '@/features/documents/components/DocumentActions'
import { DocumentPagesDetail } from '@/features/documents/components/DocumentPagesDetail'
import { formatFileSize, parseDocumentTime } from '@/features/documents/file-types'
import { documentNote, statusView, type StatusTone } from '@/features/documents/status'
import { formatElapsed, relativeTime } from '@/lib/format-time'
import { cn } from '@/lib/utils'

const DOT: Record<StatusTone, string> = {
  busy: 'bg-foreground animate-pulse',
  ok: 'bg-success',
  error: 'bg-destructive',
  muted: 'bg-muted-foreground',
}

const CELL = 'border-b px-3 py-2.5 align-top'
// Columns shown from md up; on a phone the row keeps name, status and actions.
const WIDE = 'hidden md:table-cell'
const NUMBER = `${CELL} ${WIDE} text-right font-mono text-[12px] text-muted-foreground`

function Status({ tone, label, elapsedSeconds }: { tone: StatusTone; label: string; elapsedSeconds: number | null }) {
  return (
    <div className="space-y-1.5">
      <div className={cn('flex items-center gap-2', tone === 'error' && 'text-destructive')}>
        <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', DOT[tone])} />
        <span>{label}</span>
        {elapsedSeconds !== null && <span className="font-mono text-[11px] text-muted-foreground">{formatElapsed(elapsedSeconds)}</span>}
      </div>
      {tone === 'busy' && (
        <div aria-hidden="true" className="h-0.5 w-full max-w-28 overflow-hidden rounded-full bg-accent">
          <div className="h-full w-1/3 animate-[kira-progress_1.4s_ease-in-out_infinite] rounded-full bg-foreground/60" />
        </div>
      )}
    </div>
  )
}

interface DocumentTableProps extends Omit<DocumentActionHandlers, 'onTogglePages'> {
  documents: Document[]
  folderNames?: Map<string, string>
  selected: string[]
  onSelect: (ids: string[]) => void
  now: number
}

/** Every document with its state; actions live in the ⋯ menu of each row. */
export function DocumentTable({ documents, folderNames, selected, onSelect, now, ...handlers }: DocumentTableProps) {
  const [pagesOf, setPagesOf] = useState<string | null>(null)

  const allSelected = documents.length > 0 && documents.every((doc) => selected.includes(doc.id))
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse md:min-w-[660px] text-[13px]">
        <thead>
          <tr className="text-left text-[12px] text-muted-foreground">
            <th scope="col" className="w-11 border-b text-center">
              <label className="inline-flex size-11 cursor-pointer items-center justify-center">
                <input type="checkbox" aria-label="Chọn tất cả tệp trên trang" checked={allSelected}
                  ref={(el) => { if (el) el.indeterminate = selected.length > 0 && !allSelected }}
                  onChange={() => onSelect(allSelected ? [] : documents.map((doc) => doc.id))} />
              </label>
            </th>
            <th scope="col" className="border-b px-3 pb-2 font-medium">Tên</th>
            <th scope="col" className="w-24 border-b md:w-44 px-3 pb-2 font-medium">Trạng thái</th>
            <th scope="col" className={`${WIDE} w-16 border-b px-3 pb-2 text-right font-medium`}>Trang</th>
            <th scope="col" className={`${WIDE} w-16 border-b px-3 pb-2 text-right font-medium`}>Đoạn</th>
            <th scope="col" className={`${WIDE} w-28 border-b px-3 pb-2 font-medium`}>Cập nhật</th>
            <th scope="col" className="w-10 border-b pb-2"><span className="sr-only">Thao tác</span></th>
          </tr>
        </thead>
        <tbody>
          {documents.map((doc) => {
            const status = statusView(doc, undefined, now)
            const note = documentNote(doc)
            const folderName = doc.folder_id ? folderNames?.get(doc.folder_id) : undefined
            const updated = parseDocumentTime(doc.updated_at || doc.created_at)
            const showPages = pagesOf === doc.id
            return [
              <tr key={doc.id} className="group hover:bg-accent/30">
                <td className="border-b text-center">
                  <label className="inline-flex size-11 cursor-pointer items-center justify-center">
                    <input aria-label={`Chọn ${doc.filename}`} type="checkbox" checked={selected.includes(doc.id)}
                      onChange={(event) => onSelect(event.target.checked ? [...selected, doc.id] : selected.filter((id) => id !== doc.id))} />
                  </label>
                </td>
                <td className={CELL}>
                  {doc.status !== 'cancelled' ? (
                    <button type="button" onClick={() => handlers.onOpen(doc)} className="flex items-center gap-2 text-left font-medium [overflow-wrap:anywhere] hover:underline focus-visible:underline focus-visible:outline-none">
                      <FileText className="hidden size-4 shrink-0 text-muted-foreground sm:block" aria-hidden="true" />{doc.filename}
                    </button>
                  ) : (
                    <span className="font-medium">{doc.filename}</span>
                  )}
                  {folderName && <span className="flex items-center gap-1 break-all text-xs text-muted-foreground">
                    <Folder className="size-3 shrink-0" aria-hidden="true" /><span className="sr-only">Thư mục </span>{folderName}
                  </span>}
                  <div className={cn('text-[12px]', note?.error ? 'text-destructive' : 'text-muted-foreground')}>
                    {note ? note.text : formatFileSize(doc.file_size)}
                  </div>
                </td>
                <td className={CELL}><Status {...status} /></td>
                <td className={NUMBER}>{doc.page_count || '—'}</td>
                <td className={NUMBER}>{doc.chunk_count || '—'}</td>
                <td className={`${CELL} ${WIDE} text-muted-foreground`}>{updated ? relativeTime(updated, now) : '—'}</td>
                <td className={`${CELL} py-2`}>
                  <DocumentActions
                    doc={doc}
                    pagesOpen={showPages}
                    onTogglePages={() => setPagesOf(showPages ? null : doc.id)}
                    {...handlers}
                  />
                </td>
              </tr>,
              showPages && (
                <tr key={`${doc.id}-pages`}>
                  <td colSpan={7} className="border-b bg-card px-3 py-3 text-[12px]">
                    <DocumentPagesDetail documentId={doc.id} />
                  </td>
                </tr>
              ),
            ]
          })}
        </tbody>
      </table>
    </div>
  )
}
