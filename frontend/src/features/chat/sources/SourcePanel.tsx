'use client'

import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import { IconButton } from '@/components/ui/icon-button'
import { provisionLabel } from '@/features/chat/legal-citation'
import { CitationPagePreview } from '@/features/chat/sources/CitationPagePreview'
import { DocumentView } from '@/features/chat/sources/DocumentView'
import { readableExcerpt } from '@/features/chat/sources/excerpt'
import { useSourcesStore } from '@/features/chat/stores/sources-store'
import { fileExtension } from '@/features/documents/file-types'
import { cn } from '@/lib/utils'

type Source = ReturnType<typeof useSourcesStore.getState>['sources'][number]

function SourceCard({ source, active, onOpen }: { source: Source; active: boolean; onOpen: () => void }) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    if (active) ref.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
  }, [active])
  const legal = source.legal
  const provision = legal ? provisionLabel(legal.provision) : ''

  return (
    <article
      ref={ref}
      aria-current={active ? 'true' : undefined}
      className={cn('scroll-mt-3 space-y-3 rounded-lg p-3 transition-colors', active ? 'bg-accent/60' : 'hover:bg-accent/30')}
    >
      <header className="flex items-center gap-2.5">
        {source.number !== undefined && (
          <span className="flex h-[18px] min-w-[18px] items-center justify-center rounded bg-foreground/10 px-1 font-mono text-[11px] font-medium">
            {source.number}
          </span>
        )}
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium" title={source.title}>{source.title}</span>
        {source.page !== undefined && <span className="shrink-0 font-mono text-[11px] text-muted-foreground">trang {source.page}</span>}
      </header>
      {legal && (
        <p className="flex flex-wrap items-center gap-x-2 text-[12px]">
          {provision && <span className="font-medium">{provision}</span>}
          <span className="font-mono text-muted-foreground">{legal.documentNumber}</span>
          {legal.status && <span className="rounded border px-1.5 text-[11px] text-muted-foreground">{legal.status}</span>}
        </p>
      )}
      {source.headingPath.length > 0 && (
        <p className="truncate text-[12px] text-muted-foreground" title={source.headingPath.join(' › ')}>
          {source.headingPath.join(' › ')}
        </p>
      )}
      {source.isPdf && source.document_id && (
        <CitationPagePreview documentId={source.document_id} page={source.page} boxes={source.boxes} />
      )}
      {source.snippet.trim() && (
        <p className="max-h-48 overflow-y-auto whitespace-pre-line break-words rounded-md bg-muted px-3 py-2.5 text-[13px] leading-relaxed text-foreground/85">
          {readableExcerpt(source.snippet)}
        </p>
      )}
      {legal?.url ? (
        <a href={legal.url} target="_blank" rel="noreferrer" className="text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          Xem văn bản trên vbpl.vn
        </a>
      ) : source.document_id && (
        <button type="button" onClick={onOpen} className="text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          Mở tài liệu
        </button>
      )}
    </article>
  )
}

/**
 * The sources of the answer in focus, in citation order; the clicked one is scrolled to and marked.
 * An opened file (an attachment or a cited document) replaces the list until the user goes back.
 */
export function SourcePanel() {
  const sources = useSourcesStore((state) => state.sources)
  const activeSourceId = useSourcesStore((state) => state.activeSourceId)
  const setOpen = useSourcesStore((state) => state.setIsOpen)
  const document = useSourcesStore((state) => state.document)
  const openDocument = useSourcesStore((state) => state.openDocument)
  const closeDocument = useSourcesStore((state) => state.closeDocument)

  if (document) {
    return <DocumentView document={document} onBack={sources.length ? closeDocument : undefined} onClose={() => setOpen(false)} />
  }

  return (
    <section aria-label="Nguồn trích dẫn" className="flex h-full min-w-0 flex-col bg-sidebar">
      <div className="flex h-11 shrink-0 items-center justify-between border-b pl-4 pr-2">
        <h2 className="text-[13px] font-medium">
          Nguồn {sources.length > 0 && <span className="ml-1 font-mono text-[11px] text-muted-foreground">{sources.length}</span>}
        </h2>
        <IconButton label="Đóng panel nguồn" onClick={() => setOpen(false)}>
          <X aria-hidden="true" />
        </IconButton>
      </div>
      {sources.length === 0 ? (
        <p className="px-4 py-10 text-center text-[13px] text-muted-foreground">Câu trả lời có trích dẫn sẽ hiện nguồn ở đây.</p>
      ) : (
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
          {sources.map((source) => (
            <SourceCard
              key={source.id}
              source={source}
              active={source.id === activeSourceId}
              onOpen={() => source.document_id && openDocument({ id: source.document_id, filename: source.title, file_type: fileExtension(source.title) })}
            />
          ))}
        </div>
      )}
    </section>
  )
}
