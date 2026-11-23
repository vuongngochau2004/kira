import type { ChatSource, Message } from '@/features/chat/types'

/** Every source cited by the saved answers of a conversation, once each, in order of appearance. */
export function conversationSources(messages: Message[]): ChatSource[] {
  const seen = new Set<string>()
  return messages
    .filter((message) => message.role === 'assistant' && !message.isStreaming && !message.unsaved)
    .flatMap((message) => message.sources ?? [])
    .filter((source) => {
      const key = source.chunk_id || source.id
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
}
