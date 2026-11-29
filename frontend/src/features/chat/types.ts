/** One chat turn as the UI holds it, live or loaded from a saved conversation. */
import type { SourceChunk, StreamingState } from '@/features/chat/streaming'
import type { AnswerPart } from '@/features/chat/answer-parts'
import type { LegalCitation } from '@/features/chat/legal-citation'

/** A cited source; saved and live citations are normalised by `ensureFlatSources`. */
export interface ChatSource extends SourceChunk {
  title?: string
  filename?: string
  legal?: LegalCitation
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
  parts?: AnswerPart[]
  /** Present only for persisted messages. Together with id, binds an action to its preview. */
  savedConversationId?: string
  streamingState?: StreamingState
  toolLabel?: string
  isStreaming?: boolean
  /** Shown dimmed until its conversation exists on the server */
  isOptimistic?: boolean
  /** Not saved: the answer did not complete */
  unsaved?: boolean
}


export interface DiagramParent {
  message_id: string
  version_id: string
}

export interface ChatSelection {
  document_ids?: string[]
  diagram_parent?: DiagramParent
}

export interface ChatSubmission extends ChatSelection {
  client_turn_id: string
}
