'use client'

import { useEffect, useId, useState } from 'react'
import type { Mermaid } from 'mermaid'
import { toMermaid, type SavedDiagram } from '@/features/chat/diagram'

let renderer: Promise<Mermaid> | undefined

function loadRenderer() {
  renderer ??= import('mermaid').then(({ default: mermaid }) => {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      htmlLabels: false,
      theme: 'neutral',
      flowchart: { htmlLabels: false },
    })
    return mermaid
  })
  return renderer
}

async function renderPreview(id: string, diagram: SavedDiagram): Promise<string> {
  const [mermaid, { default: sanitize }] = await Promise.all([loadRenderer(), import('dompurify')])
  const { svg } = await mermaid.render(id, toMermaid(diagram.graph))
  const clean = sanitize.sanitize(svg, {
    RETURN_DOM_FRAGMENT: true,
    USE_PROFILES: { svg: true, svgFilters: true },
    FORBID_TAGS: ['foreignObject', 'a', 'image', 'script'],
    FORBID_ATTR: ['href', 'xlink:href'],
  })
  const element = clean.querySelector('svg')
  if (!element) throw new Error('Missing diagram preview')
  // Mermaid leaves decimal entities escaped in text and tspan nodes with htmlLabels disabled.
  // Decode into text nodes, which remain escaped when the SVG is serialized.
  for (const label of element.querySelectorAll('text')) {
    const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT)
    while (walker.nextNode()) {
      const node = walker.currentNode
      node.textContent = node.textContent?.replace(/&#(\d+);/g, (escaped, value: string) => {
        const codePoint = Number(value)
        return codePoint > 0 && codePoint <= 0x10ffff ? String.fromCodePoint(codePoint) : escaped
      }) ?? ''
    }
  }
  return element.outerHTML
}

export function DiagramPreview({ diagram, fallback }: { diagram: SavedDiagram; fallback: string }) {
  const renderId = useId().replace(/[^a-zA-Z0-9-]/g, '')
  const [preview, setPreview] = useState<string | null | undefined>(undefined)

  useEffect(() => {
    let current = true
    renderPreview(`kira-diagram-${renderId}`, diagram).then(
      (svg) => { if (current) setPreview(svg) },
      () => { if (current) setPreview(null) },
    )
    return () => { current = false }
  }, [diagram, renderId])

  return (
    <figure className="space-y-2 rounded-lg border p-3" data-diagram-version={diagram.version_id}>
      <figcaption className="flex items-baseline gap-2 text-sm font-medium">
        {diagram.graph.title}
        {diagram.parent_version_id && <span className="text-xs text-muted-foreground">Phiên bản sửa</span>}
      </figcaption>
      {preview ? (
        <div role="img" aria-label={diagram.graph.title} className="overflow-x-auto rounded bg-white p-2" dangerouslySetInnerHTML={{ __html: preview }} />
      ) : (
        <div className="space-y-1 text-sm">
          <p role="status" className="text-muted-foreground">
            {preview === null ? 'Không thể hiển thị hình xem trước.' : 'Đang hiển thị sơ đồ…'}
          </p>
          <p className="whitespace-pre-wrap break-words">{fallback}</p>
        </div>
      )}
      {preview && (
        <details className="text-sm">
          <summary className="cursor-pointer text-muted-foreground">Xem mô tả bằng văn bản</summary>
          <p className="mt-2 whitespace-pre-wrap break-words">{fallback}</p>
        </details>
      )}
      {diagram.source_refs.length > 0 && (
        <ul className="space-y-1 text-xs text-muted-foreground" aria-label="Tài liệu dùng để vẽ">
          {diagram.source_refs.map((source) => {
            const location = source.range.unit === 'page' ? 'trang' : 'đoạn'
            const range = source.range.start === source.range.end
              ? source.range.start : `${source.range.start}–${source.range.end}`
            return <li key={`${source.document_id}-${source.snapshot}-${source.range.start}-${source.range.end}`}>{source.filename} ({location} {range})</li>
          })}
        </ul>
      )}
    </figure>
  )
}
