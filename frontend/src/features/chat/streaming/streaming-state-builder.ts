/**
 * StreamingStateBuilder - accumulate the SSE events of one chat turn.
 *
 * Event order (backend `chat/sse.py`):
 *   status and step updates -> token {text}*, optional versioned parts, citations -> done
 *   or error {message} instead of citations/done.
 * The turn is saved on the server only when `done` arrives.
 */

import type { CitationBox } from '@/features/chat/stores/sources-store'
import { readAnswerParts, type AnswerPart } from '@/features/chat/answer-parts'
import { legalCitation, type LegalCitation } from '@/features/chat/legal-citation'
import { upsertStep, type TurnStep } from '@/features/chat/turn-trace'

// ==================== Types ====================

export type StreamingState = 'connecting' | 'retrieving' | 'tool' | 'generating' | 'complete' | 'stopped' | 'error'

export interface SourceChunk {
  [key: string]: unknown
  id: string
  chunk_id?: string
  /** The `[n]` marker the answer uses for this source */
  number?: number
  content: string
  score: number
  document_id?: string
  chunk_index?: number
}

interface MessageState {
  status: StreamingState
  content: string
  toolLabel?: string
  steps: TurnStep[]
  parts?: AnswerPart[]
  /** True once `done` confirmed the answer was saved */
  finalized: boolean
  sources: SourceChunk[]
  error: string | null
  timestamp: number
}

/** Citation as sent by the backend (`chat/citations.py`) */
export interface RawCitationItem {
  number?: number
  chunk_id?: string
  id?: string
  document_id?: string
  filename?: string
  title?: string
  text?: string
  content?: string
  chunk_index?: number
  page_start?: number | null
  page_end?: number | null
  heading_path?: string[]
  boxes?: CitationBox[]
  score?: number
  [key: string]: unknown
}

interface NormalizedCitationItem extends SourceChunk {
  id: string
  /** The cited file's name; `title` is what the reader sees */
  filename: string
  legal?: LegalCitation
  chunk_id: string
  number: number
  source: string
  title: string
  snippet: string
  page_number?: number
  page_end?: number
  heading_path: string[]
  boxes: CitationBox[]
}

interface StatusChunkData {
  stage?: string
  label?: unknown
}

interface TokenChunkData {
  text?: string
}

interface CitationsChunkData {
  citations?: RawCitationItem[]
}

interface ErrorChunkData {
  message?: string
}

const INITIAL_STATE: MessageState = {
  status: 'connecting',
  content: '',
  finalized: false,
  steps: [],
  sources: [],
  error: null,
  timestamp: Date.now(),
}

// ==================== StreamingStateBuilder ====================

class StreamingStateBuilder {
  private state: MessageState = { ...INITIAL_STATE, timestamp: Date.now() }
  private partSnapshot?: { version?: unknown; parts?: unknown }

  processChunk(type: string, data: unknown): void {
    if (this.state.finalized || this.state.status === 'stopped' || this.state.status === 'error') return
    this.state.timestamp = Date.now()
    switch (type) {
      case 'status': {
        const status = data as StatusChunkData | null
        if (status?.stage === 'searching') this.state.status = 'retrieving'
        if (status?.stage === 'generating') this.state.status = 'generating'
        if (status?.stage === 'tool') {
          this.state.status = 'tool'
          this.state.toolLabel = typeof status.label === 'string' ? status.label.trim() : undefined
        }
        break
      }
      case 'step':
        this.state.steps = upsertStep(this.state.steps, data)
        break
      case 'parts':
        this.partSnapshot = data as typeof this.partSnapshot
        break
      case 'token':
        this.state.status = 'generating'
        this.state.content += (data as TokenChunkData)?.text ?? ''
        break
      case 'citations':
        this.state.sources = ensureFlatSources((data as CitationsChunkData)?.citations) ?? []
        break
      case 'done':
        this.state.finalized = true
        this.state.status = 'complete'
        this.state.parts = readAnswerParts(this.partSnapshot?.version, this.partSnapshot?.parts, this.state.content)
        break
      case 'error':
        this.state.status = 'error'
        this.state.error = (data as ErrorChunkData)?.message ?? 'Unknown error'
        this.state.sources = []
        break
      default:
        break
    }
  }

  getState(): MessageState {
    return { ...this.state, sources: [...this.state.sources] }
  }

  /** The user stopped the stream: nothing was saved, so drop the sources. */
  stop(): void {
    if (this.state.finalized) return
    this.state.status = 'stopped'
    this.state.sources = []
  }

  reset(): void {
    this.state = { ...INITIAL_STATE, timestamp: Date.now() }
    this.partSnapshot = undefined
  }
}

/** Normalise backend citations (live or from a saved message) into source chunks. */
export function ensureFlatSources(rawSources: RawCitationItem[] | undefined): NormalizedCitationItem[] | undefined {
  if (!rawSources) return undefined
  return rawSources.map((citation, index) => {
    const legal = legalCitation(citation)
    const filename = citation.filename || citation.title || 'Tài liệu'
    const title = legal ? [legal.documentNumber, citation.title].filter(Boolean).join(' ') : filename
    const text = citation.text || citation.content || ''
    const chunkId = citation.chunk_id || citation.id || `chunk-${index}`
    return {
      id: chunkId,
      filename,
      ...(legal ? { legal } : {}),
      chunk_id: chunkId,
      number: citation.number ?? index + 1,
      source: title,
      title,
      snippet: text,
      content: text,
      page_number: citation.page_start ?? undefined,
      page_end: citation.page_end ?? undefined,
      heading_path: citation.heading_path ?? [],
      boxes: citation.boxes ?? [],
      score: citation.score ?? 0,
      document_id: citation.document_id,
      chunk_index: citation.chunk_index ?? index,
    }
  })
}

export function createStreamingStateBuilder(): StreamingStateBuilder {
  return new StreamingStateBuilder()
}
