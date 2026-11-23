'use client'

import { useEffect, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { documentsAPI, type DocumentPage } from '@/features/documents/api'

/** The pages that needed OCR, with the OCR confidence or the error; loaded when shown. */
export function DocumentPagesDetail({ documentId }: { documentId: string }) {
  const [pages, setPages] = useState<DocumentPage[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    documentsAPI.pages(documentId)
      .then((result) => active && setPages(result))
      .catch(() => active && setFailed(true))
    return () => {
      active = false
    }
  }, [documentId])

  if (failed) return <p className="text-destructive">Không tải được thông tin trang.</p>
  if (pages === null) return <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-label="Đang tải" />
  const ocrPages = pages.filter((page) => page.ocr_used || page.error)
  if (ocrPages.length === 0) return <p className="text-muted-foreground">{pages.length} trang, đều đọc trực tiếp được, không cần OCR.</p>
  return (
    <ul className="space-y-1">
      {ocrPages.map((page) => (
        <li key={page.number} className="flex gap-3">
          <span className="w-14 shrink-0 font-mono text-muted-foreground">tr. {page.number}</span>
          <span className={page.error ? 'text-destructive' : undefined}>
            {page.error ?? `OCR, độ tin cậy ${Math.round((page.ocr_confidence ?? 0) * 100)}%`}
          </span>
        </li>
      ))}
    </ul>
  )
}
