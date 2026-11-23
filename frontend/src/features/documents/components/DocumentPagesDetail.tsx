'use client'

import { useState } from 'react'
import { ChevronDown, Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { documentsAPI, type DocumentPage } from '@/features/documents/api'

/** Expandable list of the pages that needed OCR, with confidence or the OCR error. */
export function DocumentPagesDetail({ documentId }: { documentId: string }) {
  const [open, setOpen] = useState(false)
  const [pages, setPages] = useState<DocumentPage[] | null>(null)
  const [failed, setFailed] = useState(false)

  const toggle = async (): Promise<void> => {
    const next = !open
    setOpen(next)
    if (!next || pages) return
    try {
      setPages(await documentsAPI.pages(documentId))
    } catch {
      setFailed(true)
    }
  }

  const ocrPages = (pages ?? []).filter((page) => page.ocr_used || page.error)

  return (
    <div className="text-xs">
      <button
        type="button"
        onClick={() => void toggle()}
        aria-expanded={open}
        className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary"
      >
        Chi tiết trang
        <ChevronDown className={cn('h-3 w-3 transition-transform', open && 'rotate-180')} aria-hidden="true" />
      </button>
      {open && (
        <div className="mt-2 rounded-md border bg-muted/20 p-2">
          {failed ? (
            <p className="text-rose-500">Không tải được thông tin trang.</p>
          ) : pages === null ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" aria-label="Đang tải" />
          ) : ocrPages.length === 0 ? (
            <p className="text-muted-foreground">Mọi trang đều đọc được trực tiếp, không cần OCR.</p>
          ) : (
            <ul className="space-y-1">
              {ocrPages.map((page) => (
                <li key={page.number} className={page.error ? 'text-rose-600 dark:text-rose-400' : 'text-foreground'}>
                  Trang {page.number}:{' '}
                  {page.error
                    ? page.error
                    : `OCR, độ tin cậy ${Math.round((page.ocr_confidence ?? 0) * 100)}%`}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
