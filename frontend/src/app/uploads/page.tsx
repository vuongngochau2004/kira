'use client'

import { useCallback, useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ArrowLeft, FileText, Loader2 } from 'lucide-react'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { AuthGuard } from '@/features/auth/components/AuthGuard'
import { useConversationStore } from '@/features/chat/stores/conversation-store'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import type { Document } from '@/features/documents/api'
import { DeleteDocumentDialog } from '@/features/documents/components/DeleteDocumentDialog'
import { DocumentPreviewDialog } from '@/features/documents/components/DocumentPreviewDialog'
import { DocumentRow } from '@/features/documents/components/DocumentRow'
import { ProcessingOverview } from '@/features/documents/components/ProcessingOverview'
import { UploadingRow } from '@/features/documents/components/UploadingRow'
import { UploadZone } from '@/features/documents/components/UploadZone'
import { uploadProblem } from '@/features/documents/file-types'
import { useConfirm } from '@/features/documents/hooks/use-confirm'
import { useDocumentOpener } from '@/features/documents/hooks/use-document-opener'
import { useDocumentsUpload } from '@/features/documents/hooks/use-documents-upload'
import { documentTracking } from '@/features/documents/tracking'

function EmptyLibrary({ loading }: { loading: boolean }) {
  if (loading) {
    return (
      <div className="flex h-48 items-center justify-center">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    )
  }
  return (
    <div className="flex h-48 flex-col items-center justify-center text-center">
      <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-muted">
        <FileText className="h-5 w-5 text-muted-foreground" />
      </div>
      <p className="text-sm text-muted-foreground">Chưa có tài liệu nào</p>
      <p className="mt-0.5 text-xs text-muted-foreground">Tải lên tài liệu để bắt đầu</p>
    </div>
  )
}

export default function UploadsPage() {
  const router = useRouter()
  const resetSources = useSourcesStore((state) => state.reset)
  const clearActiveConversation = useConversationStore((state) => state.clearActiveConversation)
  const documents = useDocumentsUpload()
  const opener = useDocumentOpener()
  const deletion = useConfirm((doc: Document) => documents.deleteDocument(doc.id))
  const cancellation = useConfirm((doc: Document) => documents.cancelDocument(doc.id))
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])

  const { uploadDocument } = documents
  const uploadFiles = useCallback((files: File[]) => {
    for (const file of files) {
      const problem = uploadProblem(file)
      if (problem) {
        alert(problem)
        continue
      }
      uploadDocument(file).catch(() => undefined) // the hook shows the error
    }
  }, [uploadDocument])

  const library = documents.documents
  const activeUploads = Object.values(documents.activeUploads)
  const uploadingCount = activeUploads.length + library.filter(
    (doc) => documents.isUploading(doc.filename) || doc.status === 'uploading'
  ).length
  const completedCount = library.filter((doc) => doc.status === 'completed').length
  const indexedChunks = library.reduce((total, doc) => total + (doc.chunk_count ?? 0), 0)
  const times = { now, activeUploadStarts: documents.activeUploadStarts, documentStarts: documents.documentStarts }

  return (
    <AuthGuard>
      <div className="flex h-screen flex-col bg-background">
        <div className="flex h-14 shrink-0 items-center border-b px-4">
          <Button
            variant="ghost"
            size="sm"
            className="gap-2"
            onClick={() => {
              clearActiveConversation()
              resetSources()
              router.push('/conversation')
            }}
          >
            <ArrowLeft className="h-4 w-4" />
            Quay lại chat
          </Button>
        </div>

        <div className="flex-1 overflow-hidden">
          <div className="mx-auto grid h-full max-w-7xl grid-rows-[auto_1fr] lg:grid-cols-[360px_minmax(0,1fr)] lg:grid-rows-1">
            <aside className="border-b lg:border-b-0 lg:border-r">
              <div className="border-b p-6">
                <h1 className="mb-1 text-2xl font-bold">Tài liệu</h1>
                <p className="text-sm text-muted-foreground">
                  Tải lên, theo dõi xử lý và dùng tài liệu để tra cứu trong chat.
                </p>
              </div>
              <div className="border-b p-6">
                <UploadZone hasDocuments={library.length > 0} onFiles={uploadFiles} />
              </div>
              {documents.error && (
                <div className="border-b px-6 py-3">
                  <div role="alert" className="rounded-lg bg-destructive/10 px-4 py-2.5 text-xs text-destructive">
                    {documents.error}
                  </div>
                </div>
              )}
              <ProcessingOverview documents={library} uploadingCount={uploadingCount} />
            </aside>

            <section className="min-h-0 overflow-hidden">
              <div className="flex h-full flex-col">
                <div className="border-b p-6">
                  <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
                    <div>
                      <h2 className="text-lg font-semibold">Danh sách tài liệu</h2>
                      <p className="text-sm text-muted-foreground">{library.length} tài liệu trong thư viện của bạn.</p>
                    </div>
                    {library.length > 0 && (
                      <p className="text-xs text-muted-foreground">
                        {completedCount} sẵn sàng
                        {indexedChunks > 0 ? ` · ${indexedChunks} đoạn đã lập chỉ mục` : ''}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex-1 overflow-y-auto">
                  <div className="p-6">
                    {library.length === 0 && activeUploads.length === 0 ? (
                      <EmptyLibrary loading={documents.isLoading} />
                    ) : (
                      <div className="space-y-1.5">
                        {activeUploads.map((upload) => (
                          <UploadingRow
                            key={upload.filename}
                            upload={upload}
                            now={now}
                            onCancel={() => documents.cancelUpload(upload.filename)}
                          />
                        ))}
                        {library.map((doc) => {
                          const uploading = documents.isUploading(doc.filename)
                          return (
                            <DocumentRow
                              key={doc.id}
                              doc={doc}
                              uploading={uploading}
                              tracking={documentTracking(doc, uploading, times)}
                              uploadDuration={documents.uploadDurations[doc.id] ?? documents.uploadDurations[doc.filename]}
                              onOpen={() => opener.open(doc)}
                              onCancel={() => cancellation.ask(doc)}
                              onDelete={() => deletion.ask(doc)}
                              onReprocessed={documents.refetch}
                            />
                          )
                        })}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </section>
          </div>
        </div>

        <DocumentPreviewDialog {...opener.previewProps} />
        <DeleteDocumentDialog
          document={deletion.target}
          busy={deletion.busy}
          onConfirm={deletion.confirm}
          onDismiss={deletion.dismiss}
        />
        <ConfirmDialog
          open={cancellation.target !== null}
          busy={cancellation.busy}
          title="Dừng xử lý tài liệu?"
          description={`Hệ thống sẽ dừng tác vụ xử lý của “${cancellation.target?.filename ?? ''}” và xoá file cùng dữ liệu đã tạo. Muốn dùng lại tài liệu này, bạn cần tải lên lại.`}
          confirmLabel="Dừng xử lý"
          busyLabel="Đang dừng"
          confirmClassName="bg-amber-600 text-white hover:bg-amber-700 dark:bg-amber-500 dark:text-amber-950 dark:hover:bg-amber-400"
          onConfirm={cancellation.confirm}
          onDismiss={cancellation.dismiss}
        />
      </div>
    </AuthGuard>
  )
}
