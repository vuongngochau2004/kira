/** Admin API of the shared legal corpus (backend `capabilities/knowledge/legal/router.py`). */
import { API_BASE, ApiError, fetchAPI } from '@/lib/api/http'

export type Validity = 'CHL' | 'HHL1P' | 'HHL'

export const VALIDITY_LABELS: Record<Validity, string> = {
  CHL: 'Còn hiệu lực',
  HHL1P: 'Hết hiệu lực một phần',
  HHL: 'Hết hiệu lực toàn bộ',
}

export interface LegalMetadata {
  source_url?: string
  vbpl_id?: string
  number?: string
  title?: string
  doc_type?: string | null
  agency?: string | null
  issued?: string | null
  effective_from?: string | null
  status?: Validity
  status_name?: string
  replaced_by?: string | null
  parser_warnings?: string[]
  fetched_at?: string
}

export interface LegalDocument {
  id: string
  filename: string
  file_type: string
  status: 'uploading' | 'processing' | 'completed' | 'failed' | 'cancelled' | string
  /** fetching (vbpl.vn) → parsing / ocr → indexing */
  stage: string | null
  error_message: string | null
  chunk_count: number
  page_count: number | null
  ocr_page_count: number | null
  legal: LegalMetadata
  created_at: string
  updated_at: string
}

export interface ImportResult {
  url: string
  document?: LegalDocument
  error?: string
}

export interface UploadMetadata {
  number: string
  title: string
  doc_type?: string
  agency?: string
  issued?: string
  effective_from?: string
  validity: Validity
}

export const legalAdminAPI = {
  list: () => fetchAPI<LegalDocument[]>('/api/v1/admin/legal'),

  importUrls: (urls: string[]) =>
    fetchAPI<ImportResult[]>('/api/v1/admin/legal/import', { method: 'POST', body: JSON.stringify({ urls }) }),

  upload: async (file: File, metadata: UploadMetadata): Promise<LegalDocument> => {
    const form = new FormData()
    form.append('file', file)
    for (const [key, value] of Object.entries(metadata)) if (value) form.append(key, value)
    const response = await fetch(`${API_BASE}/api/v1/admin/legal/upload`, { method: 'POST', credentials: 'include', body: form })
    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      throw new ApiError(error?.error?.message || error?.detail || 'Upload failed', response.status)
    }
    return response.json()
  },

  update: (id: string, changes: { status?: Validity; replaced_by?: string }) =>
    fetchAPI<{ id: string; legal: LegalMetadata }>(`/api/v1/admin/legal/${id}`, { method: 'PATCH', body: JSON.stringify(changes) }),

  refresh: (id: string) => fetchAPI<{ id: string; stage: string }>(`/api/v1/admin/legal/${id}/refresh`, { method: 'POST' }),

  remove: (id: string) => fetchAPI<{ id: string }>(`/api/v1/admin/legal/${id}`, { method: 'DELETE' }),
}

/** What the admin reads in the progress column. */
export function progressLabel(doc: Pick<LegalDocument, 'status' | 'stage'>): string {
  if (doc.status === 'failed') return 'Lỗi'
  if (doc.status === 'completed') return 'Sẵn sàng'
  if (doc.status === 'cancelled') return 'Đã dừng'
  if (doc.stage === 'fetching') return 'Đang tải từ vbpl.vn'
  if (doc.stage === 'ocr') return 'Đang đọc bằng OCR'
  if (doc.stage === 'parsing') return 'Đang đọc văn bản'
  if (doc.stage === 'indexing') return 'Đang lập chỉ mục'
  return 'Đang chờ xử lý'
}

export function isProcessing(doc: Pick<LegalDocument, 'status'>): boolean {
  return doc.status === 'uploading' || doc.status === 'processing'
}

/** One URL per line (or separated by spaces/commas); blanks and duplicates dropped. */
export function parseUrls(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).map((url) => url.trim()).filter(Boolean))]
}
