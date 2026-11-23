/** File types KIRA ingests, upload limits and how each type opens. */
/** Must match backend `documents/ingestion/parse.py` SUPPORTED_TYPES and the upload limit in `documents/router.py`. */
export const UPLOAD_TYPES = ['pdf', 'docx', 'txt', 'md'] as const
const MAX_UPLOAD_BYTES = 20 * 1024 * 1024
export const UPLOAD_ACCEPT = UPLOAD_TYPES.map((type) => `.${type}`).join(',')

/** The browser cannot show these inline, so opening one downloads it. */
export function opensAsDownload(fileType: string): boolean {
  return ['docx', 'md'].includes(fileType.toLowerCase())
}

export function fileExtension(filename: string): string {
  return filename.includes('.') ? filename.split('.').pop()!.toLowerCase() : ''
}

/** Why the file cannot be uploaded, or null when it can. */
export function uploadProblem(file: { name: string; size: number }): string | null {
  if (!(UPLOAD_TYPES as readonly string[]).includes(fileExtension(file.name))) {
    return `Loại file không được hỗ trợ. Vui lòng tải lên: ${UPLOAD_TYPES.join(', ').toUpperCase()}`
  }
  if (file.size > MAX_UPLOAD_BYTES) return 'Kích thước file không được vượt quá 20 MB'
  return null
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatElapsedTime(seconds: number): string {
  if (seconds < 60) return `${Math.max(0, seconds).toFixed(0)}s`
  return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
}

/** Backend timestamps are naive UTC. */
export function parseDocumentTime(value?: string): number | null {
  if (!value) return null
  const parsed = Date.parse(value.endsWith('Z') ? value : `${value}Z`)
  return Number.isNaN(parsed) ? null : parsed
}
