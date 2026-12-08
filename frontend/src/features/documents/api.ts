/** Chat attachment API: upload, page images, parsed text and the original file. */
import { API_BASE, ApiError, fetchAPI } from '@/lib/api/http'

export interface Document {
  id: string
  /** The conversation that owns the attachment; null until the first turn that uses it */
  conversation_id?: string | null
  filename: string
  file_type: string
  file_size: number
  status: 'uploading' | 'processing' | 'completed' | 'failed' | string
  /** While processing: 'parsing' (reading) or 'ocr' (scanned pages) */
  stage?: 'parsing' | 'ocr' | 'indexing' | null
  page_count?: number | null
  ocr_page_count?: number | null
  error_message?: string
  processing_task_id?: string
  created_at: string
  updated_at?: string
}

export const documentsAPI = {

  /** Upload one attachment; without a conversation it is bound by the first turn that uses it. */
  upload: async (file: File, conversationId?: string | null, signal?: AbortSignal): Promise<Document> => {
    const formData = new FormData()
    formData.append('file', file)
    if (conversationId) formData.append('conversation_id', conversationId)

    const response = await fetch(`${API_BASE}/api/v1/documents/upload`, {
      method: 'POST',
      credentials: 'include',  // CRITICAL: Send httpOnly cookies
      body: formData,
      signal,
    })

    if (!response.ok) {
      const error = await response.json().catch(() => ({}))
      const message = error?.error?.message || error?.detail || error?.message || 'Upload failed'
      throw new ApiError(message, response.status)
    }

    return response.json()
  },

  /** PNG of a PDF page; a bbox in PDF points times `zoom` is its position in pixels. */
  getPageImageUrl: (id: string, page: number, zoom: number): string =>
    `${API_BASE}/api/v1/documents/${id}/pages/${page}/image?zoom=${zoom}`,

  /** The parsed document as Markdown; 409 while it is still being read. */
  getText: (id: string) => fetchAPI<{ markdown: string }>(`/api/v1/documents/${id}/text`),

  getDownloadUrl: (id: string): string => {
    // No token needed - httpOnly cookies are sent automatically
    return `${API_BASE}/api/v1/documents/${id}/download`
  },
}
