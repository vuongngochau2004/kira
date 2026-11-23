import { create } from 'zustand'
import type { CitationBox } from '@/features/chat/sources/types'

export interface SourceItem {
  id: string
  type: 'pdf' | 'docx' | 'web'
  title: string
  snippet: string
  page?: number
  score: number
  document_id?: string
  boxes?: CitationBox[]
}

export interface RawSourceItem {
  id?: string
  chunk_id?: string
  title?: string
  source?: string
  filename?: string
  snippet?: string
  content?: string
  page_number?: number
  score?: number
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

function getSourceType(title: string, documentId?: string | null): 'pdf' | 'docx' | 'web' {
  const normalizedTitle = title.toLowerCase()

  if (normalizedTitle.endsWith('.docx') || normalizedTitle.endsWith('.doc')) {
    return 'docx'
  }

  if (normalizedTitle.startsWith('http') || documentId === 'web') {
    return 'web'
  }

  return 'pdf'
}

function mapSources(rawSources: RawSourceItem[] | null | undefined): SourceItem[] {
  return (rawSources ?? []).map((source, idx) => {
    const title = source.title || source.filename || source.source || 'Tài liệu'
    const documentId = source.document_id
    return {
      id: source.chunk_id || source.id || `${documentId || title}-source-${idx}`,
      type: getSourceType(title, documentId),
      title,
      snippet: source.snippet || source.content || '',
      // DOCX/TXT citations have no page; never invent one from the chunk index.
      page: source.page_number,
      score: typeof source.score === 'number' ? source.score : 0,
      document_id: documentId,
      boxes: source.boxes ?? [],
    }
  })
}

function areSourcesEqual(left: SourceItem[], right: SourceItem[]): boolean {
  if (left.length !== right.length) {
    return false
  }

  return left.every((source, index) => {
    const candidate = right[index]
    return (
      source.id === candidate.id &&
      source.type === candidate.type &&
      source.title === candidate.title &&
      source.snippet === candidate.snippet &&
      source.page === candidate.page &&
      source.score === candidate.score &&
      source.document_id === candidate.document_id &&
      JSON.stringify(source.boxes ?? []) === JSON.stringify(candidate.boxes ?? [])
    )
  })
}

export const useSourcesStore = create<SourcesState>((set) => ({
  sources: [],
  conversationId: null,
  isOpen: false,
  activeSourceId: null,

  setSources: (rawSources) =>
    set((state) => {
      const sources = mapSources(rawSources)
      const activeSourceId = state.activeSourceId && sources.some((source) => source.id === state.activeSourceId)
        ? state.activeSourceId
        : null

      if (areSourcesEqual(state.sources, sources) && state.activeSourceId === activeSourceId) {
        return state
      }

      return { sources, activeSourceId }
    }),

  replaceForConversation: (conversationId, rawSources) =>
    set((state) => {
      const sources = mapSources(rawSources)
      const isSameConversation = state.conversationId === conversationId
      const activeSourceId = isSameConversation &&
        state.activeSourceId &&
        sources.some((source) => source.id === state.activeSourceId)
          ? state.activeSourceId
          : null

      if (
        state.conversationId === conversationId &&
        state.activeSourceId === activeSourceId &&
        areSourcesEqual(state.sources, sources)
      ) {
        return state
      }

      return {
        conversationId,
        sources,
        activeSourceId,
      }
    }),

  setIsOpen: (isOpen) => set({ isOpen }),
  
  toggleOpen: () => set((state) => ({ isOpen: !state.isOpen })),

  setActiveSourceId: (activeSourceId) => set({ activeSourceId }),

  reset: () =>
    set((state) => {
      if (
        state.sources.length === 0 &&
        state.conversationId === null &&
        !state.isOpen &&
        state.activeSourceId === null
      ) {
        return state
      }

      return { sources: [], conversationId: null, isOpen: false, activeSourceId: null }
    }),
}))
