'use client'

import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import Link from 'next/link'
import { ArrowUp, Check, FileText, FolderOpen, Paperclip, Plus, Square, X } from 'lucide-react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { UPLOAD_ACCEPT, UPLOAD_TYPES } from '@/features/documents/file-types'
import { useDocumentsUpload } from '@/features/documents/hooks/use-documents-upload'

interface ChatInputProps {
  value: string
  onChange: (value: string) => void
  onSubmit: (message: string, documentIds?: string[]) => void
  isLoading: boolean
  onStop?: () => void
  autoFocus?: boolean
}

const roundButton = 'flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-default'

export const ChatInput = forwardRef<HTMLTextAreaElement, ChatInputProps>(
  ({ value, onChange, onSubmit, isLoading, onStop, autoFocus }, ref) => {
    const textarea = useRef<HTMLTextAreaElement>(null)
    const chooser = useRef<HTMLInputElement>(null)
    const uploads = useDocumentsUpload()
    useImperativeHandle(ref, () => textarea.current as HTMLTextAreaElement)
    useEffect(() => {
      if (!textarea.current) return
      textarea.current.style.height = 'auto'
      textarea.current.style.height = `${Math.min(textarea.current.scrollHeight, 200)}px`
    }, [value])

    const attachments = uploads.attachments
    const message = [value.trim(), attachments.length ? 'Tệp đính kèm: ' + attachments.map((file) => file.filename).join(', ') : ''].filter(Boolean).join('\n\n')
    const tooLong = message.length > 5000
    const canSend = value.trim() && !isLoading && !tooLong && attachments.every((file) => file.ready)
    function submit() {
      if (!canSend) return
      onSubmit(message, attachments.length ? attachments.map((file) => file.id!) : undefined)
      uploads.clear()
    }
    return (
      <form
        onSubmit={(event) => { event.preventDefault(); submit() }}
        onDragOver={(event) => { if (event.dataTransfer.types.includes('Files')) event.preventDefault() }}
        onDrop={(event) => {
          if (!event.dataTransfer.types.includes('Files')) return
          event.preventDefault()
          if (!isLoading) uploads.add(Array.from(event.dataTransfer.files))
        }}
        className="rounded-[26px] border border-input bg-background p-2.5 text-left shadow-[0_4px_22px_-8px_rgba(0,0,0,0.15)] transition-colors focus-within:border-ring dark:bg-card"
      >
        <input ref={chooser} type="file" hidden multiple accept={UPLOAD_ACCEPT} aria-label="Chọn tệp đính kèm" onChange={(event) => {
          uploads.add(Array.from(event.target.files ?? []))
          event.target.value = ''
        }} />
        {attachments.length > 0 && (
          <ul aria-label="Tệp đính kèm" aria-live="polite" className="mb-1 flex max-h-36 flex-wrap gap-2 overflow-y-auto p-1">
            {attachments.map((file) => (
              <li key={file.key} className="flex max-w-full items-center gap-2 rounded-xl border bg-card pl-3">
                <FileText className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
                <div className="min-w-0 py-1.5">
                  <p className="max-w-52 truncate text-sm font-medium" title={file.filename}>{file.filename}</p>
                  <p className={file.error ? 'text-xs text-destructive' : 'flex items-center gap-1 text-xs text-muted-foreground'}>
                    {file.ready && <Check className="size-3 text-success" aria-hidden="true" />}{file.label}
                  </p>
                </div>
                <button type="button" aria-label={`Gỡ ${file.filename} khỏi tin nhắn`} onClick={() => uploads.remove(file.key)} className={roundButton + ' hover:bg-accent'}><X className="size-4" /></button>
              </li>
            ))}
          </ul>
        )}
        {(uploads.notice || tooLong) && <p role="alert" className="px-3 py-1 text-sm text-destructive">{uploads.notice || 'Tin nhắn và tên tệp đính kèm vượt quá 5.000 ký tự.'}</p>}
        <textarea
          ref={textarea} value={value} onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit()
            }
          }}
          placeholder="Nhắn tin cho Kira…" aria-label="Câu hỏi" rows={1} autoFocus={autoFocus}
          className="block min-h-11 w-full resize-none bg-transparent px-3 py-2 text-base leading-7 outline-none placeholder:text-muted-foreground"
        />
        <div className="flex items-end justify-between gap-3">
          <DropdownMenu>
            <DropdownMenuTrigger disabled={isLoading} aria-label="Thêm tệp" title="Thêm tệp" className={roundButton + ' border bg-card hover:bg-accent disabled:opacity-50'}>
              <Plus className="size-5" aria-hidden="true" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" side="top" className="w-64 p-1.5">
              <DropdownMenuItem onSelect={() => chooser.current?.click()} className="min-h-11">
                <Paperclip aria-hidden="true" /><span>Tải tệp từ thiết bị<small className="block text-xs text-muted-foreground">{UPLOAD_TYPES.join(', ').toUpperCase()} · 20 MB/tệp</small></span>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="min-h-11"><Link href="/documents"><FolderOpen aria-hidden="true" />Mở thư viện tài liệu</Link></DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <button type={isLoading ? 'button' : 'submit'} onClick={isLoading ? onStop : undefined}
            disabled={!isLoading && !canSend} aria-label={isLoading ? 'Dừng trả lời' : 'Gửi câu hỏi'}
            className={roundButton + ' bg-primary text-primary-foreground hover:bg-primary/85 disabled:bg-accent disabled:text-muted-foreground'}>
            {isLoading ? <Square className="size-3.5 fill-current" /> : <ArrowUp className="size-5" />}
          </button>
        </div>
      </form>
    )
  }
)
ChatInput.displayName = 'ChatInput'
