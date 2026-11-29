'use client'

import { buttonVariants } from '@/components/ui/button'
import {
  isProcessing, legalAdminAPI, progressLabel, VALIDITY_LABELS, type LegalDocument, type Validity,
} from '@/features/legal-admin/api'

const WARNINGS: Record<string, string> = {
  unbalanced_quotes: 'Ngoặc kép không cân: kiểm tra các điều sửa đổi',
  duplicate_provision: 'Có điều hoặc khoản trùng số',
}

function Progress({ doc }: { doc: LegalDocument }) {
  const warnings = doc.legal.parser_warnings ?? []
  return (
    <div className="space-y-0.5 text-[12px]">
      <p className={doc.status === 'failed' ? 'text-destructive' : isProcessing(doc) ? 'animate-pulse' : undefined}>
        {progressLabel(doc)}
        {doc.status === 'completed' && <span className="text-muted-foreground"> · {doc.chunk_count} đoạn</span>}
      </p>
      {doc.error_message && <p className="text-destructive">{doc.error_message}</p>}
      {doc.ocr_page_count ? <p className="text-muted-foreground">{doc.ocr_page_count}/{doc.page_count} trang OCR</p> : null}
      {warnings.map((warning) => <p key={warning} className="text-muted-foreground">⚠ {WARNINGS[warning] ?? warning}</p>)}
    </div>
  )
}

/** Every corpus document with its validity, processing progress and actions. */
export function LegalDocumentTable({ documents, onChanged }: { documents: LegalDocument[]; onChanged: () => void }) {
  async function run(action: Promise<unknown>) {
    try {
      await action
    } catch (err) {
      window.alert(err instanceof Error ? err.message : 'Thao tác không thành công.')
    }
    onChanged()
  }

  if (!documents.length) {
    return <p className="py-10 text-center text-[13px] text-muted-foreground">Kho luật chưa có văn bản nào.</p>
  }
  return (
    <table className="w-full table-fixed border-collapse text-left text-[13px]">
      <thead className="border-b text-[12px] text-muted-foreground">
        <tr>
          <th className="w-[44%] py-2 font-medium">Văn bản</th>
          <th className="w-[20%] py-2 font-medium">Hiệu lực</th>
          <th className="w-[22%] py-2 font-medium">Tiến trình</th>
          <th className="py-2 font-medium"><span className="sr-only">Thao tác</span></th>
        </tr>
      </thead>
      <tbody>
        {documents.map((doc) => {
          const { legal } = doc
          const busy = isProcessing(doc)
          return (
            <tr key={doc.id} className="border-b align-top">
              <td className="py-2 pr-3">
                <p className="font-mono text-[12px]">{legal.number || doc.filename}</p>
                <p className="line-clamp-2">{legal.title}</p>
                <p className="text-[12px] text-muted-foreground">
                  {[legal.doc_type, legal.agency, legal.effective_from && `hiệu lực ${legal.effective_from}`].filter(Boolean).join(' · ')}
                </p>
                {legal.source_url && (
                  <a href={legal.source_url} target="_blank" rel="noreferrer" className="text-[12px] text-muted-foreground underline-offset-2 hover:underline">vbpl.vn</a>
                )}
              </td>
              <td className="py-2 pr-3">
                <select
                  aria-label={`Tình trạng hiệu lực của ${legal.number || doc.filename}`}
                  value={legal.status ?? ''}
                  disabled={!legal.status}
                  onChange={(event) => run(legalAdminAPI.update(doc.id, { status: event.target.value as Validity }))}
                  className="h-8 w-full rounded-md border bg-background px-2 text-[12px]"
                >
                  {!legal.status && <option value="">Chưa có</option>}
                  {Object.entries(VALIDITY_LABELS).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                </select>
                {legal.replaced_by && <p className="mt-1 text-[12px] text-muted-foreground">Thay thế bởi {legal.replaced_by}</p>}
              </td>
              <td className="py-2 pr-3"><Progress doc={doc} /></td>
              <td className="space-x-1 py-2 text-right">
                <button type="button" disabled={busy} onClick={() => run(legalAdminAPI.refresh(doc.id))} className={buttonVariants({ size: 'sm', variant: 'outline' })}>
                  Cập nhật
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm(`Xóa ${legal.number || doc.filename} khỏi kho luật?`)) void run(legalAdminAPI.remove(doc.id))
                  }}
                  className={buttonVariants({ size: 'sm', variant: 'ghost' })}
                >
                  Xóa
                </button>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
