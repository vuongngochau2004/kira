import { create } from 'zustand'
import type { LegalCitation } from '@/features/chat/legal-citation'

/** Where a citation sits on a PDF page, in PDF points (origin top-left). */
export interface CitationBox {
  page: number
  bbox: [number, number, number, number]
}

/** One cited passage as the source panel shows it. */
interface SourceItem {
  id: string
  /** The `[n]` the answer uses for it */
  number?: number
  title: string
  snippet: string
  /** First page; DOCX/TXT/MD citations have none */
  page?: number
  headingPath: string[]
  document_id?: string
  boxes: CitationBox[]
  /** Only a PDF has page images to preview */
  isPdf: boolean
  legal?: LegalCitation
}

/** A citation as the backend or `ensureFlatSources` hands it over. */
interface RawSourceItem {
  id?: string
  chunk_id?: string
  number?: number
  title?: string
  source?: string
  filename?: string
  snippet?: string
  content?: string
  page_number?: number
  heading_path?: string[]
  document_id?: string
  boxes?: CitationBox[]
  legal?: LegalCitation
  [key: string]: unknown
}

/** A file shown whole in the panel: an attachment or a cited document. */
export interface PanelDocument {
  id: string
  filename: string
  file_type: string
}

interface SourcesState {
  sources: SourceItem[]
  /** When set, the panel shows this file instead of the source list */
  document: PanelDocument | null
  conversationId: string | null
  isOpen: boolean
  activeSourceId: string | null
  openSource: (rawSources: RawSourceItem[], index: number) => void
  openDocument: (document: PanelDocument) => void
  closeDocument: () => void
  replaceForConversation: (conversationId: string | null, rawSources: RawSourceItem[]) => void
  setIsOpen: (isOpen: boolean) => void
  toggleOpen: () => void
  reset: () => void
}

function mapSources(rawSources: RawSourceItem[] | null | undefined): SourceItem[] {
  const seenChunks = new Set<string>()
  return (rawSources ?? []).map((source, index) => {
    const title = source.title || source.filename || source.source || 'Tài liệu'
    const chunk = source.chunk_id || source.id || `${source.document_id || title}-source-${index}`
    // A chunk can appear in more than one independently cited answer part.
    const id = seenChunks.has(chunk) ? `${chunk}#${index}` : chunk
    seenChunks.add(chunk)
    return {
      id,
      number: source.number,
      title,
      snippet: source.snippet || source.content || '',
      // DOCX/TXT citations have no page; never invent one from the chunk index.
      page: source.page_number,
      headingPath: source.heading_path ?? [],
      document_id: source.document_id,
      boxes: source.boxes ?? [],
      isPdf: /\.pdf$/i.test(String(source.filename || title)),
      ...(source.legal ? { legal: source.legal } : {}),
    }
  })
}

const sameSources = (left: SourceItem[], right: SourceItem[]): boolean =>
  JSON.stringify(left) === JSON.stringify(right)

export const useSourcesStore = create<SourcesState>((set) => ({
  sources: [],
  document: null,
  conversationId: null,
  isOpen: false,
  activeSourceId: null,

  openSource: (rawSources, index) => {
    const sources = mapSources(rawSources)
    set({ sources, document: null, activeSourceId: sources[index]?.id ?? null, isOpen: true })
  },

  openDocument: (document) => set({ document, isOpen: true }),

  closeDocument: () => set({ document: null }),

  replaceForConversation: (conversationId, rawSources) =>
    set((state) => {
      const sources = mapSources(rawSources)
      const keepActive = state.conversationId === conversationId && sources.some((source) => source.id === state.activeSourceId)
      const activeSourceId = keepActive ? state.activeSourceId : null
      if (state.conversationId === conversationId && state.activeSourceId === activeSourceId && sameSources(state.sources, sources)) {
        return state
      }
      const document = state.conversationId === conversationId ? state.document : null
      return { conversationId, sources, activeSourceId, document }
    }),

  setIsOpen: (isOpen) => set({ isOpen }),

  toggleOpen: () => set((state) => ({ isOpen: !state.isOpen })),

  reset: () =>
    set((state) => {
      if (state.sources.length === 0 && state.conversationId === null && !state.isOpen && state.activeSourceId === null && state.document === null) {
        return state
      }
      return { sources: [], document: null, conversationId: null, isOpen: false, activeSourceId: null }
    }),
}))
