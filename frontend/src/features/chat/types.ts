/** One chat turn as the UI holds it, live or loaded from a saved conversation. */
import type { SourceChunk, StreamingState } from '@/features/chat/streaming'

/** A cited source; saved and live citations are normalised by `ensureFlatSources`. */
export interface ChatSource extends SourceChunk {
  title?: string
  source?: string
  snippet?: string
  page_number?: number
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: Date
  sources?: ChatSource[]
  streamingState?: StreamingState
  isStreaming?: boolean
  /** Shown dimmed until its conversation exists on the server */
  isOptimistic?: boolean
  /** Not saved: the answer did not complete */
  unsaved?: boolean
}
