'use client'

import { useEffect, useRef, useState } from 'react'
import { documentsAPI } from '@/features/documents/api'
import type { CitationBox } from '@/features/chat/sources/types'

/** Render scale requested from the backend: image pixels = PDF points × zoom. */
export const PREVIEW_ZOOM = 1.5

interface ImageSize {
  width: number
  height: number
}

/** Position of a bbox (PDF points) over an image rendered at `zoom`, as percentages. */
export function highlightStyle(bbox: CitationBox['bbox'], zoom: number, image: ImageSize): React.CSSProperties {
  const [x0, y0, x1, y1] = bbox
  const percent = (value: number, total: number): string => `${((value * zoom) / total) * 100}%`
  return {
    left: percent(x0, image.width),
    top: percent(y0, image.height),
    width: percent(x1 - x0, image.width),
    height: percent(y1 - y0, image.height),
  }
}

function PageImage({ documentId, page, boxes }: { documentId: string; page: number; boxes: CitationBox[] }) {
  const [size, setSize] = useState<ImageSize | null>(null)
  const [failed, setFailed] = useState(false)
  const firstHighlight = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    if (size) firstHighlight.current?.scrollIntoView?.({ block: 'center' })
  }, [size])

  if (failed) {
    return <p className="text-xs text-muted-foreground">Không hiển thị được trang {page}.</p>
  }

  return (
    <div className="relative w-full">
      {/* Authenticated, per-user page render: next/image optimisation does not apply. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={documentsAPI.getPageImageUrl(documentId, page, PREVIEW_ZOOM)}
        alt={`Trang ${page}`}
        className="block h-auto w-full rounded border"
        onLoad={(event) => setSize({
          width: event.currentTarget.naturalWidth,
          height: event.currentTarget.naturalHeight,
        })}
        onError={() => setFailed(true)}
      />
      {size && boxes.map((box, index) => (
        <span
          key={`${page}-${index}`}
          ref={index === 0 ? firstHighlight : undefined}
          data-testid="citation-highlight"
          aria-hidden="true"
          className="pointer-events-none absolute rounded-sm bg-yellow-300/35 ring-2 ring-yellow-500/70"
          style={highlightStyle(box.bbox, PREVIEW_ZOOM, size)}
        />
      ))}
    </div>
  )
}

/** The cited PDF page(s) with the cited blocks highlighted. */
export function CitationPagePreview({ documentId, page, boxes = [] }: {
  documentId: string
  page?: number
  boxes?: CitationBox[]
}) {
  const pages = [...new Set(boxes.map((box) => box.page))].sort((a, b) => a - b)
  if (pages.length === 0 && page) pages.push(page)
  if (pages.length === 0) return null

  return (
    <div className="max-h-[28rem] space-y-2 overflow-y-auto rounded-lg bg-muted/30 p-2 custom-scrollbar">
      {pages.map((number) => (
        <figure key={number} className="space-y-1">
          <figcaption className="text-[11px] font-medium text-muted-foreground">Trang {number}</figcaption>
          <PageImage documentId={documentId} page={number} boxes={boxes.filter((box) => box.page === number)} />
        </figure>
      ))}
    </div>
  )
}
