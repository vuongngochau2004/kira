'use client'

import { Suspense, useEffect, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ChevronRight, Folder, FolderInput, FolderOpen, FolderPlus, LibraryBig, Loader2 } from 'lucide-react'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { PageHeader } from '@/components/layout/PageHeader'
import { buttonVariants } from '@/components/ui/button'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI, type Document, type DocumentFolder } from '@/features/documents/api'
import { DeleteDocumentDialog } from '@/features/documents/components/DeleteDocumentDialog'
import { DocumentPreviewDialog } from '@/features/documents/components/DocumentPreviewDialog'
import { DocumentTable } from '@/features/documents/components/DocumentTable'
import { LibraryFolderDialog } from '@/features/documents/components/LibraryFolderDialog'
import { useConfirm } from '@/features/documents/hooks/use-confirm'
import { useDocumentList } from '@/features/documents/hooks/use-document-list'
import { useDocumentOpener } from '@/features/documents/hooks/use-document-opener'

const PAGE_SIZE = 50

function DocumentLibrary({ folderId }: { folderId: string | null }) {
  const owner = useAuthStore((state) => state.user?.id)
  const cache = useQueryClient()
  const folderKey = ['document-folders', owner]
  const folders = useQuery({ queryKey: folderKey, queryFn: documentsAPI.folders, enabled: Boolean(owner) })
  const library = useDocumentList(true)
  const docs = library.data ?? []
  const opener = useDocumentOpener()
  const active = folders.data?.find((folder) => folder.id === folderId)
  const [selected, setSelected] = useState<string[]>([])
  const [dialog, setDialog] = useState<{ documents: Document[] } | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [page, setPage] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  async function change(action: (id: string) => Promise<unknown>, doc: Document) {
    setError('')
    try {
      await action(doc.id)
      setSelected((ids) => ids.filter((id) => id !== doc.id))
      await library.refetch()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể cập nhật tài liệu.')
    }
  }
  const deletion = useConfirm((doc: Document) => change(documentsAPI.delete, doc))
  const cancellation = useConfirm((doc: Document) => change(documentsAPI.cancel, doc))
  const visible = folderId ? docs.filter((doc) => doc.folder_id === folderId) : docs
  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const rows = visible.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)
  const chosen = rows.filter((doc) => selected.includes(doc.id))
  const folderNames = new Map(folders.data?.map((folder) => [folder.id, folder.name]))
  const problem = error || library.error?.message || folders.error?.message || (folderId && folders.isSuccess && !active ? 'Không tìm thấy thư mục.' : '')
  const counts = new Map<string, number>()
  for (const doc of docs) if (doc.folder_id) counts.set(doc.folder_id, (counts.get(doc.folder_id) || 0) + 1)

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="Tài liệu" />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[1080px] space-y-8 px-4 py-7 md:px-8 md:py-10">
          {folderId && <Link href="/documents" className="flex min-h-11 items-center gap-2 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" />Tất cả tài liệu</Link>}
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="min-w-0">
              <h2 className="break-words text-2xl font-semibold tracking-tight md:text-3xl">{active?.name ?? 'Thư viện tài liệu'}</h2>
              <p className="mt-1.5 text-sm text-muted-foreground">{active ? `${visible.length} tệp` : 'Xem lại và sắp xếp các tệp bạn đã tải lên trong trò chuyện.'}</p>
            </div>
            {!active && <button className={buttonVariants({ variant: 'outline' }) + ' min-h-11'} type="button" onClick={() => setDialog({ documents: [] })}><FolderPlus />Tạo thư mục</button>}
          </div>
          {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
          {notice && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
          {!active && Boolean(folders.data?.length) && <section aria-label="Thư mục">
            <h3 className="mb-3 font-medium">Thư mục</h3>
            <div className="grid max-h-52 gap-3 overflow-y-auto p-1 sm:grid-cols-2 lg:grid-cols-3">
              {folders.data?.map((folder) => <Link key={folder.id} href={`/documents?folder=${folder.id}`} className="flex min-w-0 items-center gap-3 rounded-xl border bg-card p-4 text-left transition-colors hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring">
                <Folder className="size-6 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{folder.name}</span><span className="text-xs text-muted-foreground">{counts.get(folder.id) || 0} tệp</span></span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
              </Link>)}
            </div>
          </section>}
          <section aria-label="Danh sách tệp">
            <div className="mb-3 flex min-h-11 flex-wrap items-center justify-between gap-2">
              <h3 className="font-medium">{active ? 'Tệp trong thư mục' : 'Tất cả tài liệu'}</h3>
              {chosen.length > 0 && <button type="button" className={buttonVariants({ variant: 'secondary' }) + ' min-h-11'} onClick={() => setDialog({ documents: chosen })}><FolderInput />Chuyển {chosen.length} tệp</button>}
            </div>
            {library.isLoading || (folderId && folders.isLoading) ? <p role="status" className="flex items-center justify-center gap-2 py-12 text-sm"><Loader2 className="size-4 motion-safe:animate-spin" />Đang tải tài liệu…</p> : rows.length ? (
              <DocumentTable documents={rows} folderNames={active ? undefined : folderNames} selected={chosen.map((doc) => doc.id)} onSelect={setSelected} now={now} onOpen={opener.open} onReprocess={(doc) => void change(documentsAPI.reprocess, doc)} onCancel={cancellation.ask} onDelete={deletion.ask} />
            ) : !problem && <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed px-4 py-12 text-center">
              {active ? <FolderOpen className="mb-2 size-7 text-muted-foreground" /> : <LibraryBig className="mb-2 size-7 text-muted-foreground" />}
              <p className="font-medium">{active ? 'Thư mục này đang trống' : 'Bạn chưa tải lên tài liệu nào'}</p>
              <p className="text-sm text-muted-foreground">{active ? 'Chọn tệp trong thư viện rồi chuyển vào thư mục này.' : 'Dùng nút + trong ô chat để thêm tài liệu.'}</p>
              {!active && <Link href="/conversation" className={buttonVariants({ variant: 'outline' }) + ' mt-2'}>Mở trò chuyện</Link>}
            </div>}
            {pages > 1 && <div className="mt-3 flex items-center justify-end gap-3 text-sm">
              <button type="button" disabled={current === 0} className={buttonVariants({ variant: 'ghost' })} onClick={() => { setPage(current - 1); setSelected([]) }}>Trước</button>
              {current + 1} / {pages}
              <button type="button" disabled={current + 1 === pages} className={buttonVariants({ variant: 'ghost' })} onClick={() => { setPage(current + 1); setSelected([]) }}>Sau</button>
            </div>}
          </section>
        </div>
      </div>
      {dialog && <LibraryFolderDialog folders={folders.data ?? []} documents={dialog.documents}
        onClose={() => setDialog(null)} onCreated={(folder) => {
          cache.setQueryData<DocumentFolder[]>(folderKey, (old = []) => [...old, folder].sort((a, b) => a.name.localeCompare(b.name, 'vi')))
          void folders.refetch()
        }} onSaved={() => {
          setNotice(dialog.documents.length ? `Đã chuyển ${dialog.documents.length} tệp.` : 'Đã tạo thư mục.')
          setDialog(null); setSelected([]); void library.refetch()
        }} />}
      <DocumentPreviewDialog {...opener.previewProps} />
      <DeleteDocumentDialog document={deletion.target} busy={deletion.busy} onConfirm={deletion.confirm} onDismiss={deletion.dismiss} />
      <ConfirmDialog open={cancellation.target !== null} busy={cancellation.busy} title="Dừng xử lý tài liệu?"
        description={`Dừng xử lý sẽ xoá tệp “${cancellation.target?.filename ?? ''}” và dữ liệu đã tạo. Bạn có thể tải lại tệp từ ô chat.`}
        confirmLabel="Dừng xử lý" busyLabel="Đang dừng" onConfirm={cancellation.confirm} onDismiss={cancellation.dismiss} />
    </div>
  )
}

function LibraryRoute() {
  const folderId = useSearchParams().get('folder')
  return <DocumentLibrary key={folderId ?? 'all'} folderId={folderId} />
}

export default function DocumentsPage() {
  return <Suspense fallback={<PageHeader title="Tài liệu" />}><LibraryRoute /></Suspense>
}
