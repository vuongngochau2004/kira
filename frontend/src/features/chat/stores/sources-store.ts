import { create } from 'zustand'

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
  [key: string]: unknown
}

interface SourcesState {
  sources: SourceItem[]
  conversationId: string | null
  isOpen: boolean
  activeSourceId: string | null
  setSources: (rawSources: RawSourceItem[]) => void
  replaceForConversation: (conversationId: string | null, rawSources: RawSourceItem[]) => void
  setIsOpen: (isOpen: boolean) => void
  toggleOpen: () => void
  setActiveSourceId: (id: string | null) => void
  reset: () => void
}

function mapSources(rawSources: RawSourceItem[] | null | undefined): SourceItem[] {
  return (rawSources ?? []).map((source, index) => {
    const title = source.title || source.filename || source.source || 'Tài liệu'
    return {
      id: source.chunk_id || source.id || `${source.document_id || title}-source-${index}`,
      number: source.number,
      title,
      snippet: source.snippet || source.content || '',
      // DOCX/TXT citations have no page; never invent one from the chunk index.
      page: source.page_number,
      headingPath: source.heading_path ?? [],
      document_id: source.document_id,
      boxes: source.boxes ?? [],
    }
  })
}

const sameSources = (left: SourceItem[], right: SourceItem[]): boolean =>
  JSON.stringify(left) === JSON.stringify(right)

export const useSourcesStore = create<SourcesState>((set) => ({
  sources: [],
  conversationId: null,
  isOpen: false,
  activeSourceId: null,

  setSources: (rawSources) =>
    set((state) => {
      const sources = mapSources(rawSources)
      const activeSourceId = sources.some((source) => source.id === state.activeSourceId) ? state.activeSourceId : null
      if (sameSources(state.sources, sources) && state.activeSourceId === activeSourceId) return state
      return { sources, activeSourceId }
    }),

  replaceForConversation: (conversationId, rawSources) =>
    set((state) => {
      const sources = mapSources(rawSources)
      const keepActive = state.conversationId === conversationId && sources.some((source) => source.id === state.activeSourceId)
      const activeSourceId = keepActive ? state.activeSourceId : null
      if (state.conversationId === conversationId && state.activeSourceId === activeSourceId && sameSources(state.sources, sources)) {
        return state
      }
      return { conversationId, sources, activeSourceId }
    }),

  setIsOpen: (isOpen) => set({ isOpen }),

  toggleOpen: () => set((state) => ({ isOpen: !state.isOpen })),

  setActiveSourceId: (activeSourceId) => set({ activeSourceId }),

  reset: () =>
    set((state) => {
      if (state.sources.length === 0 && state.conversationId === null && !state.isOpen && state.activeSourceId === null) {
        return state
      }
      return { sources: [], conversationId: null, isOpen: false, activeSourceId: null }
    }),
}))
