/** Chat API: SSE streaming client and conversations. */
import { API_BASE, ApiError, fetchAPI } from '@/lib/api/http'
import type { ChatSubmission } from '@/features/chat/types'
import { z } from 'zod'
import { preparedActionSchema, type PreparedAction } from '@/features/chat/answer-parts'

/** Event types of `POST /api/v1/chat/stream` (backend `chat/sse.py`) */
export interface SSEChunk {
  type: 'status' | 'step' | 'token' | 'parts' | 'citations' | 'done' | 'error'
  data: unknown
}

const sseChunkSchema = z.object({
  type: z.enum(['status', 'step', 'token', 'parts', 'citations', 'done', 'error']),
  data: z.unknown().optional(),
})

const tokenChunkSchema = z.object({ text: z.string() })

// ==================== SSE Streaming Client ====================

/**
 * SSE Client for real-time chat streaming
 * Handles connection, parsing, and error recovery
 */
class SSEClient {
  private controller: AbortController | null = null
  private reader: ReadableStreamDefaultReader<Uint8Array> | null = null
  private decoder = new TextDecoder()
  private buffer = ''

  /**
   * Connect to SSE stream and yield chunks
   */
  async *stream(
    endpoint: string,
    body: unknown,
    signal?: AbortSignal
  ): AsyncGenerator<SSEChunk, void, unknown> {
    this.controller = new AbortController()
    const requestSignal = signal || this.controller.signal

    try {
      const response = await fetch(`${API_BASE}${endpoint}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
        signal: requestSignal,
        credentials: 'include',
      })

      if (!response.ok) {
        let errorMessage = 'Stream connection failed'
        try {
          const cloned = response.clone()
          const errorData = await cloned.json().catch(async () => {
            const text = await cloned.text()
            return { detail: text }
          })
          errorMessage = errorData?.error?.message || errorData?.detail || errorData?.message || errorMessage
        } catch {
          // Ignore parse errors
        }
        throw new ApiError(errorMessage, response.status)
      }

      if (!response.body) {
        throw new ApiError('Response body is null', undefined)
      }

      this.reader = response.body.getReader()

      while (true) {
        const { done, value } = await this.reader.read()

        if (done) break

        // Decode and process chunks
        this.buffer += this.decoder.decode(value, { stream: true })

        // Process complete SSE messages
        const lines = this.buffer.split('\n\n')
        this.buffer = lines.pop() || ''

        for (const line of lines) {
          if (!line.trim()) continue

          // Parse SSE format: "data: {json}"
          const match = line.match(/^data:\s*(.+)$/m)
          if (match) {
            try {
              const parsed = sseChunkSchema.safeParse(JSON.parse(match[1]))
              if (!parsed.success) continue
              if (parsed.data.type === 'token' && !tokenChunkSchema.safeParse(parsed.data.data).success) continue
              yield { type: parsed.data.type, data: parsed.data.data }
            } catch {
              // Ignore parse errors
            }
          }
        }
      }
    } catch (error) {
      // Ignore abort errors (user cancellation)
      if (error instanceof Error && error.name === 'AbortError') {
        return
      }
      throw error
    } finally {
      this.cleanup()
    }
  }

  /**
   * Cancel the ongoing stream
   */
  abort(): void {
    this.controller?.abort()
    this.cleanup()
  }

  private cleanup(): void {
    this.reader?.cancel().catch(() => {})
    this.reader = null
    this.controller = null
    this.buffer = ''
  }
}

/** Chat API */
export const chatAPI = {
  decideAction: async (
    conversationId: string, messageId: string, action: PreparedAction, decision: 'confirm' | 'cancel',
  ): Promise<PreparedAction> => {
    const path = [conversationId, 'messages', messageId, 'actions', action.operation_id, decision].map(encodeURIComponent).join('/')
    const updated = await fetchAPI<unknown>(`/api/v1/chat/conversations/${path}`, {
      method: 'POST',
      body: JSON.stringify({ arguments: action.arguments }),
    })
    return preparedActionSchema.parse(updated)
  },
  /**
   * Stream chat response with SSE
   * Returns an async generator that yields chunks
   */
  streamMessage: (
    message: string,
    conversationId?: string,
    signal?: AbortSignal,
    submission?: ChatSubmission,
  ): AsyncGenerator<SSEChunk, void, unknown> => {
    const client = new SSEClient()
    return client.stream('/api/v1/chat/stream', {
      message,
      conversation_id: conversationId,
      ...submission,
    }, signal)
  },
}

/** Conversations API */
export interface Conversation {
  id: string
  user_id: string
  title: string | null
  source: string
  status: string
  created_at: string
  updated_at: string
}

export interface ConversationMessage {
  id: string
  conversation_id: string
  role: string
  content: string
  metadata: Record<string, unknown>
  created_at: string
  sources?: Array<Record<string, unknown>>
}

interface ConversationDetail extends Conversation {
  messages: ConversationMessage[]
}

interface ConversationListResponse {
  total: number
  page: number
  page_size: number
  items: Conversation[]
}

export const conversationsAPI = {
  list: async (page = 1, pageSize = 20, search = ''): Promise<ConversationListResponse> => {
    interface RawConversationListResponse {
      total: number
      page?: number
      page_size?: number
      limit?: number
      offset?: number
      conversations?: Conversation[]
      items?: Conversation[]
    }
    const params = new URLSearchParams({
      limit: String(pageSize),
      offset: String((page - 1) * pageSize),
    })
    if (search.trim()) params.set('search', search.trim())
    const data = await fetchAPI<RawConversationListResponse>(`/api/v1/chat/conversations?${params}`)
    return {
      total: data.total,
      page: data.page || page,
      page_size: data.page_size || data.limit || pageSize,
      items: data.conversations || data.items || [],
    }
  },

  create: (source = 'web', title?: string) =>
    fetchAPI<Conversation>('/api/v1/chat/conversations', {
      method: 'POST',
      body: JSON.stringify({ source, title }),
    }),

  get: (id: string) =>
    fetchAPI<ConversationDetail>(`/api/v1/chat/conversations/${id}`),

  update: (id: string, data: { title?: string; status?: string }) =>
    fetchAPI<Conversation>(`/api/v1/chat/conversations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  delete: (id: string) =>
    fetchAPI(`/api/v1/chat/conversations/${id}`, { method: 'DELETE' }),
}
