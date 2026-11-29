'use client'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { PageHeader } from '@/components/layout/PageHeader'
import { useAuthStore } from '@/features/auth/store'
import { isProcessing, legalAdminAPI } from '@/features/legal-admin/api'
import { ImportByUrl, UploadLegalFile } from '@/features/legal-admin/components/LegalImportForms'
import { LegalDocumentTable } from '@/features/legal-admin/components/LegalDocumentTable'

const LEGAL_KEY = ['admin', 'legal'] as const
const POLL_MS = 3000

/** The shared legal corpus: add documents, follow their processing, correct their validity. */
export default function LegalCorpusPage() {
  const isAdmin = useAuthStore((state) => state.user?.role === 'admin')
  const queryClient = useQueryClient()
  const { data, isPending, error } = useQuery({
    queryKey: LEGAL_KEY,
    queryFn: legalAdminAPI.list,
    enabled: isAdmin,
    refetchInterval: (query) => (query.state.data?.some(isProcessing) ? POLL_MS : false),
  })
  const refresh = () => void queryClient.invalidateQueries({ queryKey: LEGAL_KEY })

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="Kho luật" />
      {!isAdmin ? (
        <p className="px-4 py-10 text-center text-[13px] text-muted-foreground">Chỉ quản trị viên quản lý kho luật.</p>
      ) : (
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-5 md:px-8">
          <div className="mx-auto max-w-5xl space-y-3">
            <ImportByUrl onQueued={refresh} />
            <UploadLegalFile onQueued={refresh} />
          </div>
          <div className="mx-auto max-w-5xl">
            {isPending ? (
              <p className="text-[13px] text-muted-foreground">Đang tải danh sách…</p>
            ) : error ? (
              <p role="alert" className="text-[13px] text-destructive">Không tải được kho luật.</p>
            ) : (
              <LegalDocumentTable documents={data ?? []} onChanged={refresh} />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
