/**
 * StreamingStateBuilder - Simple, clear accumulation of streaming chunks
 *
 * Design: Just accumulate data, don't parse or transform
 * - Each chunk type has its own accumulator
 * - Clear separation of concerns
 */


// ==================== Types ====================

export type StreamingState = 'connecting' | 'routing' | 'retrieving' | 'generating' | 'complete' | 'stopped' | 'error'

export interface RoutingInfo {
  router: string
  intent?: string
}

export interface RetrievalStage {
  iteration: number
  strategy: 'dense' | 'hybrid'
  chunksRetrieved: number      // Number of chunks retrieved
  uniqueDocuments: number      // Number of unique documents
  topDocuments?: string[]      // Top document IDs (max 3)
}

export interface SourceChunk {
  [key: string]: unknown
  id: string
  chunk_id?: string
  content: string
  score: number
  document_id?: string
  chunk_index?: number
}

/**
 * Complete message state after processing all chunks
 */
export interface MessageState {
  /** Current streaming state */
  status: StreamingState
  /** Routing information */
  routing: RoutingInfo | null
  /** Retrieval stages */
  retrieval: RetrievalStage[]
  /** Main response content (from 'content' chunks) */
  content: string
  /** Whether the displayed answer is still awaiting verification. */
  provisional: boolean
  /** A final metadata event confirms that the answer was persisted. */
  finalized: boolean
  attempt: number | null
  /** Source citations */
  sources: SourceChunk[]
  /** Error message if any */
  error: string | null
  /** Timestamp of last update */
  timestamp: number
}

// ==================== Constants ====================

const INITIAL_STATE: MessageState = {
  status: 'connecting',
  routing: null,
  retrieval: [],
  content: '',
  provisional: false,
  finalized: false,
  attempt: null,
  sources: [],
  error: null,
  timestamp: Date.now(),
}

// ==================== StreamingStateBuilder ====================

export interface RoutingChunkData {
  router?: string
  intent?: string
  [key: string]: unknown
}

export interface RetrievalChunkData {
  iteration?: number
  strategy?: string
  chunks_retrieved?: number
  docs_retrieved?: number
  unique_documents?: number
  top_documents?: string[]
  [key: string]: unknown
}

export interface ContentChunkData {
  text?: string
  provisional?: boolean
  attempt?: number
  [key: string]: unknown
}

export interface MetadataChunkData {
  citations?: RawCitationItem[]
  sources?: RawCitationItem[]
  [key: string]: unknown
}

export interface ErrorChunkData {
  error?: string
  [key: string]: unknown
}

export interface RawCitationItem {
  id?: string
  chunk_id?: string
  filename?: string
  source?: string
  title?: string
  text?: string
  content?: string
  snippet?: string
  page?: number
  page_number?: number
  score?: number
  confidence?: number
  grounding_score?: number
  document_id?: string
  chunk_index?: number
  metadata?: {
    document_id?: string
    chunk_index?: number
    [key: string]: unknown
  }
  chunks?: RawCitationItem[]
  [key: string]: unknown
}

export interface NormalizedCitationItem extends RawCitationItem {
  id: string
  chunk_id: string
  content: string
  score: number
}

export class StreamingStateBuilder {
  private state: MessageState = { ...INITIAL_STATE }

  /**
   * Process a single SSE chunk and update state
   */
  processChunk(type: string, data: unknown): void {
    this.state.timestamp = Date.now()

    switch (type) {
      case 'routing':
        this.processRouting(data as RoutingChunkData)
        break

      case 'retrieval':
        this.processRetrieval(data as RetrievalChunkData)
        break

      case 'content':
        this.processContent(data as ContentChunkData)
        break

      case 'content_replace':
        this.processContentReplace(data as ContentChunkData)
        break

      case 'metadata':
        this.processMetadata(data as MetadataChunkData)
        break

      case 'done':
        this.processDone()
        break

      case 'error':
        this.processError(data as ErrorChunkData)
        break

      default:
        console.log(`[StreamingStateBuilder] Unknown chunk type: ${type}`)
    }
  }

  /**
   * Get current immutable state snapshot
   */
  getState(): MessageState {
    return {
      status: this.state.status,
      routing: this.state.routing,
      retrieval: [...this.state.retrieval],
      content: this.state.content,
      provisional: this.state.provisional,
      finalized: this.state.finalized,
      attempt: this.state.attempt,
      sources: [...this.state.sources],
      error: this.state.error,
      timestamp: this.state.timestamp,
    }
  }

  /**
   * Finalize and get complete state
   */
  finalize(): MessageState {
    return {
      ...this.getState(),
      status: 'complete',
    }
  }

  /** Keep an interrupted preview locally without treating it as a saved answer. */
  stop(): void {
    if (this.state.finalized) return
    this.state.status = 'stopped'
    this.state.sources = []
  }

  /**
   * Reset builder for new message
   */
  reset(): void {
    this.state = { ...INITIAL_STATE }
  }

  // ==================== Private Methods ====================

  private processRouting(data: RoutingChunkData): void {
    this.state.status = 'routing'
    if (data?.router) {
      this.state.routing = {
        router: data.router,
        intent: data.intent,
      }
    }
  }

  private processRetrieval(data: RetrievalChunkData): void {
    this.state.status = 'retrieving'

    const iteration = data?.iteration ?? 1
    const strategy = data?.strategy ?? 'hybrid'
    // Support both old (docs_retrieved) and new (chunks_retrieved) field names
    const chunksRetrieved = data?.chunks_retrieved ?? data?.docs_retrieved ?? 0
    const uniqueDocuments = data?.unique_documents ?? 1
    const topDocuments = data?.top_documents ?? []

    this.state.retrieval.push({
      iteration,
      strategy: strategy.toLowerCase() === 'hybrid' ? 'hybrid' : 'dense',
      chunksRetrieved,
      uniqueDocuments,
      topDocuments,
    })
  }

  private processContent(data: ContentChunkData): void {
    this.state.status = 'generating'
    const text = data?.text ?? ''
    if (data?.provisional === true) {
      if (this.state.attempt !== data.attempt) {
        this.state.content = ''
      }
      this.state.attempt = data.attempt ?? null
      this.state.provisional = true
      this.state.sources = []
    }
    if (text) {
      this.state.content += text
    }
  }

  private processContentReplace(data: ContentChunkData): void {
    if (typeof data?.text !== 'string') return
    this.state.content = data.text
    this.state.provisional = data.provisional === true
    this.state.attempt = data.attempt ?? this.state.attempt
    this.state.sources = []
    this.state.status = 'generating'
  }

  private processMetadata(data: MetadataChunkData): void {
    this.state.status = 'generating'
    this.state.provisional = false
    this.state.finalized = true

    if (data?.citations) {
      this.state.sources = ensureFlatSources(data.citations) || []
    } else if (data?.sources) {
      this.state.sources = ensureFlatSources(data.sources) || []
    }
  }

  private processDone(): void {
    if (this.state.status !== 'error' && this.state.status !== 'stopped') {
      this.state.status = 'complete'
    }
  }

  private processError(data: ErrorChunkData): void {
    this.state.status = 'error'
    this.state.error = data?.error ?? 'Unknown error'
    if (!this.state.finalized) {
      this.state.content = ''
      this.state.sources = []
      this.state.provisional = false
    }
  }
}

/**
 * Normalizes/flattens raw sources (which might be in the grouped or flat format)
 * into a flat list of SourceChunk/CitationSource items.
 */
export function ensureFlatSources(rawSources: RawCitationItem[] | undefined): NormalizedCitationItem[] | undefined {
  if (!rawSources) return undefined
  if (rawSources.length === 0) return []

  // Check if it is grouped structure (contains 'chunks')
  const isGrouped = rawSources.some(s => s && 'chunks' in s)
  if (!isGrouped) {
    return rawSources.map((citation: RawCitationItem, idx: number) => {
      const docTitle = citation.filename || citation.source || citation.title || 'Tài liệu'
      const textVal = citation.text || citation.content || citation.snippet || ''
      const chunkId = citation.chunk_id || citation.id || `chunk-${idx}`
      return {
        id: chunkId,
        chunk_id: chunkId,
        source: docTitle,
        title: docTitle,
        snippet: textVal,
        content: textVal,
        content_length: textVal.length,
        page_number: citation.page_number ?? citation.page,
        score: citation.score ?? citation.confidence ?? 0.9,
        grounding_score: citation.grounding_score ?? citation.score ?? citation.confidence,
        document_id: citation.document_id ?? citation.metadata?.document_id,
        chunk_index: citation.chunk_index ?? citation.metadata?.chunk_index ?? idx,
        page: citation.page_number ?? citation.page,
      }
    })
  }

  return rawSources.flatMap((doc: RawCitationItem, docIdx: number) => {
    const docTitle = doc.filename || doc.title || 'Tài liệu'
    const docId = doc.document_id || `doc-${docIdx}`

    return (doc.chunks || []).map((chunk: RawCitationItem, chunkIdx: number) => {
      const id = chunk.chunk_id || chunk.id || `${docId}-chunk-${chunkIdx}`
      return {
        id,
        chunk_id: id,
        source: docTitle,
        title: docTitle,
        snippet: chunk.snippet || chunk.content || '',
        content: chunk.content || chunk.snippet || '',
        content_length: chunk.content ? chunk.content.length : (chunk.snippet ? chunk.snippet.length : 0),
        page_number: chunk.page,
        score: chunk.score ?? 0.9,
        grounding_score: chunk.grounding_score ?? chunk.score,
        document_id: docId,
        chunk_index: chunk.chunk_index ?? chunkIdx,
        page: chunk.page
      }
    })
  })
}

// ==================== Factory Function ====================

export function createStreamingStateBuilder(): StreamingStateBuilder {
  return new StreamingStateBuilder()
}
