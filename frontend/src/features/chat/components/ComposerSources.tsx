'use client'

import { useRef, useState } from 'react'
import { Paperclip, X } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { documentsAPI, type Document } from '@/features/documents/api'
import { DOCUMENTS_KEY, useDocumentList } from '@/features/documents/hooks/use-document-list'
import { isBusy, processingLabel } from '@/features/documents/status'
import type { DiagramParent } from '@/features/chat/types'

export const MAX_SELECTED_DOCUMENTS = 5
export type SelectedDiagram = DiagramParent & { title: string }

interface ComposerSourcesProps {
  selected: Document[]
  parent: SelectedDiagram | null
  disabled: boolean
  onSelect: (document: Document) => void
  onRemove: (id: string) => void
  onRemoveParent: () => void
  onUploadPending: (pending: boolean) => void
}

export function ComposerSources({
  selected, parent, disabled, onSelect, onRemove, onRemoveParent, onUploadPending,
}: ComposerSourcesProps) {
  const { data, isPending } = useDocumentList()
  const queryClient = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const documents = (data ?? []).filter((item) =>
    item.status !== 'cancelled' && !selected.some((document) => document.id === item.id))
  const canAdd = !disabled && !uploading && selected.length < MAX_SELECTED_DOCUMENTS

  async function upload(file: File | undefined) {
    if (!file || !canAdd) return
    setError(null)
    setUploading(true)
    onUploadPending(true)
    try {
      const document = await documentsAPI.upload(file)
      onSelect(document)
      await queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể tải tài liệu lên.')
    } finally {
      setUploading(false)
      onUploadPending(false)
    }
  }

  return (
    <div className="space-y-2">
      {(selected.length > 0 || parent) && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Ngữ cảnh đã chọn">
          {selected.map((item) => (
            <li key={item.id} className="flex max-w-full items-center gap-1 rounded border px-2 py-1 text-xs">
              <span className="truncate">{item.filename}</span>
              {isBusy(item) && <span className="shrink-0 text-muted-foreground">{processingLabel(item)}</span>}
              <button type="button" disabled={disabled} aria-label={`Bỏ chọn ${item.filename}`} onClick={() => onRemove(item.id)}>
                <X size={14} aria-hidden="true" />
              </button>
            </li>
          ))}
          {parent && (
            <li className="flex max-w-full items-center gap-1 rounded border px-2 py-1 text-xs">
              <span className="truncate">Sơ đồ đang sửa · {parent.title}</span>
              <button type="button" disabled={disabled} aria-label="Bỏ chọn phiên bản sơ đồ" onClick={onRemoveParent}>
                <X size={14} aria-hidden="true" />
              </button>
            </li>
          )}
        </ul>
      )}
      <div className="flex flex-wrap gap-2 text-xs">
        <input
          ref={input}
          type="file"
          accept=".pdf,.docx,.txt,.md"
          hidden
          onChange={(event) => {
            void upload(event.target.files?.[0])
            event.target.value = ''
          }}
        />
        <button type="button" disabled={!canAdd} onClick={() => input.current?.click()} className="flex items-center gap-1 rounded border px-2 py-1 disabled:opacity-50">
          <Paperclip size={13} aria-hidden="true" />
          {uploading ? 'Đang tải lên…' : 'Tải tệp'}
        </button>
        <select
          aria-label="Chọn tài liệu trong thư viện"
          value=""
          disabled={!canAdd || documents.length === 0}
          className="max-w-full rounded border bg-card px-2 py-1 disabled:opacity-50"
          onChange={(event) => {
            const document = documents.find((item) => item.id === event.target.value)
            if (document) onSelect(document)
          }}
        >
          <option value="">{isPending ? 'Đang tải thư viện…' : 'Chọn từ thư viện'}</option>
          {documents.map((item) => (
            <option key={item.id} value={item.id}>
              {item.filename} · {new Date(item.created_at).toLocaleString('vi-VN')} · {Math.ceil(item.file_size / 1024)} KB
            </option>
          ))}
        </select>
        {selected.length === MAX_SELECTED_DOCUMENTS && <span className="self-center text-muted-foreground">Tối đa 5 tài liệu</span>}
      </div>
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
    </div>
  )
}
