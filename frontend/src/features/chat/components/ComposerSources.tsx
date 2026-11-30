'use client'

import { useRef, useState } from 'react'
import { FileText, Paperclip, X } from 'lucide-react'
import { documentsAPI, type Document } from '@/features/documents/api'
import { UPLOAD_ACCEPT, UPLOAD_TYPES, uploadProblem } from '@/features/documents/file-types'
import { isBusy, processingLabel } from '@/features/documents/status'
import type { DiagramParent } from '@/features/chat/types'

export const MAX_SELECTED_DOCUMENTS = 5
export type SelectedDiagram = DiagramParent & { title: string }

const chip = 'flex max-w-full items-center gap-2 rounded-xl border bg-card pl-3'
const removeButton = 'flex size-11 shrink-0 items-center justify-center rounded-full hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50'

interface SelectedSourcesProps {
  selected: Document[]
  parent: SelectedDiagram | null
  disabled: boolean
  onRemove: (id: string) => void
  onRemoveParent: () => void
}

/** The documents and diagram version this turn will use, above the message box. */
export function SelectedSources({ selected, parent, disabled, onRemove, onRemoveParent }: SelectedSourcesProps) {
  if (!selected.length && !parent) return null
  return (
    <ul aria-label="Ngữ cảnh đã chọn" aria-live="polite" className="mb-1 flex max-h-36 flex-wrap gap-2 overflow-y-auto p-1">
      {selected.map((item) => (
        <li key={item.id} className={chip}>
          <FileText className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
          <div className="min-w-0 py-1.5">
            <p className="max-w-52 truncate text-sm font-medium" title={item.filename}>{item.filename}</p>
            {isBusy(item) && <p className="text-xs text-muted-foreground">{processingLabel(item)}</p>}
          </div>
          <button type="button" disabled={disabled} aria-label={`Bỏ chọn ${item.filename}`} onClick={() => onRemove(item.id)} className={removeButton}>
            <X className="size-4" aria-hidden="true" />
          </button>
        </li>
      ))}
      {parent && (
        <li className={chip}>
          <p className="max-w-52 truncate py-1.5 text-sm">Sơ đồ đang sửa · {parent.title}</p>
          <button type="button" disabled={disabled} aria-label="Bỏ chọn phiên bản sơ đồ" onClick={onRemoveParent} className={removeButton}>
            <X className="size-4" aria-hidden="true" />
          </button>
        </li>
      )}
    </ul>
  )
}

interface AddSourcesProps {
  /** The open conversation; a new chat's files are bound by its first turn */
  conversationId: string | null
  selected: Document[]
  disabled: boolean
  onSelect: (document: Document) => void
  onUploadPending: (pending: boolean) => void
}

/** The paperclip: attach files from the device to this conversation. */
export function AddSources({ conversationId, selected, disabled, onSelect, onUploadPending }: AddSourcesProps) {
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(0)
  const inFlight = useRef(0)
  const room = MAX_SELECTED_DOCUMENTS - selected.length - uploading
  const canAdd = !disabled && room > 0

  async function upload(files: File[]) {
    if (!canAdd || !files.length) return
    const problems = files.flatMap((file) => {
      const reason = uploadProblem(file)
      return reason ? [`${file.name}: ${reason}`] : []
    })
    const accepted = files.filter((file) => !uploadProblem(file)).slice(0, room)
    const skipped = files.length - problems.length - accepted.length
    if (skipped > 0) problems.push(`Mỗi tin nhắn dùng tối đa ${MAX_SELECTED_DOCUMENTS} tài liệu.`)
    setError(problems.length ? problems.join(' · ') : null)
    if (!accepted.length) return
    inFlight.current += accepted.length
    setUploading(inFlight.current)
    onUploadPending(true)
    const results = await Promise.allSettled(accepted.map((file) => documentsAPI.upload(file, conversationId)))
    const failures: string[] = []
    results.forEach((result, index) => {
      if (result.status === 'fulfilled') onSelect(result.value)
      else failures.push(`${accepted[index].name}: ${result.reason instanceof Error ? result.reason.message : 'Không thể tải tài liệu lên.'}`)
    })
    if (failures.length) setError([...problems, ...failures].join(' · '))
    inFlight.current -= accepted.length
    setUploading(inFlight.current)
    if (inFlight.current === 0) onUploadPending(false)
  }

  return (
    <div className="flex min-w-0 items-center gap-2">
      <input
        ref={input}
        type="file"
        multiple
        accept={UPLOAD_ACCEPT}
        hidden
        aria-label="Chọn tệp đính kèm"
        onChange={(event) => {
          void upload(Array.from(event.target.files ?? []))
          event.target.value = ''
        }}
      />
      <button
        type="button"
        disabled={!canAdd}
        onClick={() => input.current?.click()}
        aria-label="Đính kèm tệp"
        title={`Đính kèm tệp · ${UPLOAD_TYPES.join(', ').toUpperCase()} · 20 MB/tệp`}
        className="flex size-11 shrink-0 items-center justify-center rounded-full border bg-card transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50"
      >
        <Paperclip className="size-5" aria-hidden="true" />
      </button>
      {uploading > 0 && <span role="status" className="text-xs text-muted-foreground">Đang tải lên {uploading} tệp…</span>}
      {!uploading && selected.length >= MAX_SELECTED_DOCUMENTS && <span className="text-xs text-muted-foreground">Tối đa {MAX_SELECTED_DOCUMENTS} tài liệu</span>}
      {error && <p role="alert" className="min-w-0 text-xs text-destructive">{error}</p>}
    </div>
  )
}
