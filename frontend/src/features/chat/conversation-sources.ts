import type { ChatSource, Message } from '@/features/chat/types'

/** Sources of the latest saved answer; the panel shows them until a citation of another answer is clicked. */
export function latestAnswerSources(messages: Message[]): ChatSource[] {
  const answer = [...messages]
    .reverse()
    .find((message) => message.role === 'assistant' && !message.isStreaming && !message.unsaved)
  return answer?.sources ?? []
}
