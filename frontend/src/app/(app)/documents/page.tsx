'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { Loader2, Upload } from 'lucide-react'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { PageHeader } from '@/components/layout/PageHeader'
import { documentsAPI, type Document } from '@/features/documents/api'
import { DeleteDocumentDialog } from '@/features/documents/components/DeleteDocumentDialog'
import { DocumentPreviewDialog } from '@/features/documents/components/DocumentPreviewDialog'
import { DocumentTable } from '@/features/documents/components/DocumentTable'
import { UPLOAD_ACCEPT, UPLOAD_TYPES, uploadProblem } from '@/features/documents/file-types'
import { useConfirm } from '@/features/documents/hooks/use-confirm'
import { useDocumentOpener } from '@/features/documents/hooks/use-document-opener'
import { useDocumentsUpload } from '@/features/documents/hooks/use-documents-upload'
import { cn } from '@/lib/utils'

const HINT = `${UPLOAD_TYPES.join(', ').toUpperCase()} · tối đa 20 MB · thả file vào bất kỳ đâu trên trang này`

export default function DocumentsPage() {
  const library = useDocumentsUpload()
  const opener = useDocumentOpener()
  const deletion = useConfirm((doc: Document) => library.deleteDocument(doc.id))
  const cancellation = useConfirm((doc: Document) => library.cancelDocument(doc.id))
  const fileInput = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])

  const { uploadDocument, refetch } = library
  const upload = useCallback((files: File[]) => {
    const problems: string[] = []
    for (const file of files) {
      const reason = uploadProblem(file)
      if (reason) problems.push(`${file.name}: ${reason}`)
      else uploadDocument(file).catch(() => undefined) // the hook shows the error
    }
    setProblem(problems.length ? problems.join(' · ') : null)
  }, [uploadDocument])

  const reprocess = useCallback(async (doc: Document) => {
    try {
      await documentsAPI.reprocess(doc.id)
      setProblem(null)
    } catch (err) {
      setProblem(err instanceof Error ? err.message : 'Không xử lý lại được tài liệu.')
    }
    await refetch()
  }, [refetch])

  const uploads = Object.values(library.activeUploads)
  const empty = library.documents.length === 0 && uploads.length === 0
  const error = problem ?? library.error

  return (
    <div
      className="relative flex h-full min-h-0 flex-col"
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes('Files')) return
        event.preventDefault()
        setDragging(true)
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false)
      }}
      onDrop={(event) => {
        event.preventDefault()
        setDragging(false)
        upload(Array.from(event.dataTransfer.files))
      }}
    >
      <PageHeader
        title={
          <span className="text-foreground">
            Tài liệu {library.documents.length > 0 && <span className="ml-1 font-mono text-[11px] text-muted-foreground">{library.documents.length}</span>}
          </span>
        }
        actions={
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            className="flex h-7 items-center gap-1.5 rounded-md bg-primary px-2.5 text-[13px] font-medium text-primary-foreground hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            <Upload className="size-3.5" aria-hidden="true" />
            Tải lên
          </button>
        }
      />
      <input
        ref={fileInput}
        type="file"
        multiple
        accept={UPLOAD_ACCEPT}
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => {
          upload(Array.from(event.target.files ?? []))
          event.target.value = ''
        }}
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[1100px] px-4 py-5 md:px-6">
          {error && (
            <p role="alert" className="mb-4 rounded-lg border border-destructive/30 px-3 py-2 text-[13px] text-destructive">{error}</p>
          )}
          {library.isLoading && empty ? (
            <div className="flex justify-center py-20"><Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Đang tải" /></div>
          ) : empty ? (
            <div className="flex flex-col items-center gap-3 py-24 text-center">
              <p className="text-[15px] font-medium">Chưa có tài liệu</p>
              <p className="max-w-sm text-[13px] text-muted-foreground">Tải lên văn bản nội bộ để hỏi đáp có trích dẫn tới đúng trang.</p>
              <button
                type="button"
                onClick={() => fileInput.current?.click()}
                className="mt-2 h-8 rounded-md border px-3 text-[13px] hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
              >
                Chọn tệp
              </button>
            </div>
          ) : (
            <DocumentTable
              documents={library.documents}
              uploads={uploads}
              now={now}
              onCancelUpload={library.cancelUpload}
              onOpen={opener.open}
              onReprocess={(doc) => void reprocess(doc)}
              onCancel={cancellation.ask}
              onDelete={deletion.ask}
            />
          )}
          <p className="mt-6 text-center text-[12px] text-muted-foreground">{HINT}</p>
        </div>
      </div>

      <div
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-2 flex items-center justify-center rounded-xl border-2 border-dashed border-foreground/40 bg-background/80 text-[15px] font-medium transition-opacity',
          dragging ? 'opacity-100' : 'opacity-0'
        )}
      >
        Thả để tải lên
      </div>

      <DocumentPreviewDialog {...opener.previewProps} />
      <DeleteDocumentDialog document={deletion.target} busy={deletion.busy} onConfirm={deletion.confirm} onDismiss={deletion.dismiss} />
      <ConfirmDialog
        open={cancellation.target !== null}
        busy={cancellation.busy}
        title="Dừng xử lý tài liệu?"
        description={`Hệ thống sẽ dừng xử lý “${cancellation.target?.filename ?? ''}” và xoá file cùng dữ liệu đã tạo. Muốn dùng lại tài liệu này, bạn cần tải lên lại.`}
        confirmLabel="Dừng xử lý"
        busyLabel="Đang dừng"
        onConfirm={cancellation.confirm}
        onDismiss={cancellation.dismiss}
      />
    </div>
  )
}
