/** Documents API: upload, list, delete, reprocess, pages, chunks and downloads. */
import { API_BASE, ApiError, fetchAPI } from '@/lib/api/http'

export interface Document {
  id: string
  filename: string
  file_type: string
  file_size: number
  status: 'uploading' | 'processing' | 'completed' | 'failed' | string
  /** While processing: 'parsing' (reading/OCR) or 'indexing' (chunking/embedding) */
  stage?: 'parsing' | 'ocr' | 'indexing' | null
  chunk_count?: number
  page_count?: number | null
  ocr_page_count?: number | null
  error_message?: string
  processing_task_id?: string
  created_at: string
  updated_at?: string
}

/** One page of a parsed document (backend `GET /documents/{id}/pages`) */
export interface DocumentPage {
  number: number
  width: number
  height: number
  ocr_used: boolean
  ocr_confidence: number | null
  error: string | null
}

/** Documents API */
export const documentsAPI = {
  list: async (): Promise<Document[]> => {
    const data = await fetchAPI<{ documents?: Document[]; items?: Document[] }>('/api/v1/documents/?page_size=100')
    return data.documents || data.items || []
  },

  upload: async (file: File, signal?: AbortSignal): Promise<Document> => {
    const formData = new FormData()
    formData.append('file', file)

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

  delete: async (id: string): Promise<void> => {
    await fetchAPI<void>(`/api/v1/documents/${id}`, {
      method: 'DELETE',
    })
  },

  cancel: async (id: string): Promise<{ document_id: string; success: boolean; message: string; status?: string }> => {
    return fetchAPI<{ document_id: string; success: boolean; message: string; status?: string }>(`/api/v1/documents/${id}/cancel`, {
      method: 'POST',
    })
  },


  /** Parse and index again (e.g. once OCR is available). */
  reprocess: async (id: string): Promise<void> => {
    await fetchAPI<unknown>(`/api/v1/documents/${id}/process`, { method: 'POST' })
  },

  pages: async (id: string): Promise<DocumentPage[]> => {
    const data = await fetchAPI<{ pages: DocumentPage[] }>(`/api/v1/documents/${id}/pages`)
    return data.pages
  },

  /** PNG of a PDF page; a bbox in PDF points times `zoom` is its position in pixels. */
  getPageImageUrl: (id: string, page: number, zoom: number): string =>
    `${API_BASE}/api/v1/documents/${id}/pages/${page}/image?zoom=${zoom}`,

  getDownloadUrl: (id: string): string => {
    // No token needed - httpOnly cookies are sent automatically
    return `${API_BASE}/api/v1/documents/${id}/download`
  },

  getChunks: async (id: string): Promise<Array<{ id: string; chunk_index: number; content: string; metadata?: Record<string, unknown> }>> => {
    return fetchAPI<Array<{ id: string; chunk_index: number; content: string; metadata?: Record<string, unknown> }>>(`/api/v1/documents/${id}/chunks`)
  },
}
