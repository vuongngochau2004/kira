'use client'

import { useRef, useState } from 'react'
import Link from 'next/link'
import { FileText, FolderOpen, Paperclip, Plus, X } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI, type Document } from '@/features/documents/api'
import { UPLOAD_ACCEPT, UPLOAD_TYPES, uploadProblem } from '@/features/documents/file-types'
import { documentKey, useDocumentList } from '@/features/documents/hooks/use-document-list'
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
  selected: Document[]
  disabled: boolean
  onSelect: (document: Document) => void
  onUploadPending: (pending: boolean) => void
}

/** The + menu: upload files from the device or pick documents from the library. */
export function AddSources({ selected, disabled, onSelect, onUploadPending }: AddSourcesProps) {
  const owner = useAuthStore((state) => state.user?.id)
  const { data, isPending } = useDocumentList()
  const queryClient = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(0)
  const inFlight = useRef(0)
  const documents = (data ?? []).filter((item) =>
    item.status !== 'cancelled' && !selected.some((document) => document.id === item.id))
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
    const results = await Promise.allSettled(accepted.map((file) => documentsAPI.upload(file)))
    const failures: string[] = []
    results.forEach((result, index) => {
      if (result.status === 'fulfilled') onSelect(result.value)
      else failures.push(`${accepted[index].name}: ${result.reason instanceof Error ? result.reason.message : 'Không thể tải tài liệu lên.'}`)
    })
    if (failures.length) setError([...problems, ...failures].join(' · '))
    inFlight.current -= accepted.length
    setUploading(inFlight.current)
    if (inFlight.current === 0) onUploadPending(false)
    await queryClient.invalidateQueries({ queryKey: documentKey(owner) })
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
      <DropdownMenu>
        <DropdownMenuTrigger
          disabled={!canAdd}
          aria-label="Thêm tệp"
          title="Thêm tệp"
          className="flex size-11 shrink-0 items-center justify-center rounded-full border bg-card transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50"
        >
          <Plus className="size-5" aria-hidden="true" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" className="max-h-96 w-72 overflow-y-auto p-1.5">
          <DropdownMenuItem onAction={() => input.current?.click()} className="min-h-11">
            <Paperclip aria-hidden="true" />
            <span>Tải tệp từ thiết bị<small className="block text-xs text-muted-foreground">{UPLOAD_TYPES.join(', ').toUpperCase()} · 20 MB/tệp</small></span>
          </DropdownMenuItem>
          <DropdownMenuItem asChild className="min-h-11">
            <Link href="/documents"><FolderOpen aria-hidden="true" />Mở thư viện tài liệu</Link>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>{isPending ? 'Đang tải thư viện…' : documents.length ? 'Chọn từ thư viện' : 'Thư viện chưa có tài liệu khác'}</DropdownMenuLabel>
          {documents.map((item) => (
            <DropdownMenuItem key={item.id} onSelect={() => onSelect(item)} className="min-h-11">
              <FileText aria-hidden="true" />
              <span className="min-w-0">
                <span className="block truncate">{item.filename}</span>
                <small className="block text-xs text-muted-foreground">
                  {new Date(item.created_at).toLocaleDateString('vi-VN')} · {Math.ceil(item.file_size / 1024)} KB
                </small>
              </span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      {uploading > 0 && <span role="status" className="text-xs text-muted-foreground">Đang tải lên {uploading} tệp…</span>}
      {!uploading && selected.length >= MAX_SELECTED_DOCUMENTS && <span className="text-xs text-muted-foreground">Tối đa {MAX_SELECTED_DOCUMENTS} tài liệu</span>}
      {error && <p role="alert" className="min-w-0 text-xs text-destructive">{error}</p>}
    </div>
  )
}
