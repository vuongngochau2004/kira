'use client'

import { useCallback, useState } from 'react'
import { documentsAPI, type Document } from '@/features/documents/api'
import { opensAsDownload } from '@/features/documents/file-types'

/** Open a document: preview it in a dialog, or download types the browser cannot show. */
export function useDocumentOpener() {
  const [preview, setPreview] = useState<{ id: string; filename: string } | null>(null)

  const open = useCallback((doc: Pick<Document, 'id' | 'filename' | 'file_type'>) => {
    if (!opensAsDownload(doc.file_type)) {
      setPreview({ id: doc.id, filename: doc.filename })
      return
    }
    const link = document.createElement('a')
    link.href = documentsAPI.getDownloadUrl(doc.id)
    link.setAttribute('download', doc.filename)
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }, [])

  return {
    open,
    /** Props for `DocumentPreviewDialog` */
    previewProps: {
      documentId: preview?.id ?? null,
      filename: preview?.filename ?? '',
      isOpen: preview !== null,
      onClose: () => setPreview(null),
    },
  }
}
