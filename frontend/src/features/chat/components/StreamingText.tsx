'use client'

import { memo } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { cn } from '@/lib/utils'
import type { SourceChunk } from '@/features/chat/streaming'

interface StreamingTextProps {
  content: string
  isStreaming?: boolean
  className?: string
  sources?: SourceChunk[]
  onCitationClick?: (index: number, source: SourceChunk) => void
}

/** `[1]` or `[1, 3]`, as `chat/citations.py` MARKER accepts them. */
const CITATION_MARKER = /\[(\d+(?:\s*,\s*\d+)*)\]/g

/**
 * Every `[n]` (also inside `[1, 3]`) becomes a link to the cited source with that number;
 * numbers without a source are dropped. The live answer is raw LLM text, so this mirrors the
 * backend's check of the saved answer.
 */
export const linkCitations = (content: string, sources?: SourceChunk[]): string => {
  if (!content) return ''
  const numbers = new Set((sources ?? []).map((source) => source.number))
  return content.replace(CITATION_MARKER, (_match, list: string) =>
    list
      .split(',')
      .map((n) => n.trim())
      .filter((n) => numbers.has(Number(n)))
      .map((n) => `[${n}](#source-${n})`)
      .join('')
  )
}

/** While streaming: plain text and a blinking caret (markdown is parsed once the answer is complete). */
const StreamingContent = memo(({ content }: { content: string }) => (
  <div className="whitespace-pre-wrap">
    {content}
    <span
      aria-hidden="true"
      className="ml-0.5 inline-block h-4 w-px bg-foreground align-middle"
      style={{ animation: 'cursor-blink 1s step-end infinite' }}
    />
  </div>
))
StreamingContent.displayName = 'StreamingContent'

const CITATION_CHIP =
  'mx-0.5 inline-flex min-w-[18px] items-center justify-center rounded px-1 align-[1px] font-mono text-[11px] leading-[18px] ' +
  'bg-foreground/10 text-foreground transition-colors hover:bg-foreground/20 focus-visible:outline-2 focus-visible:outline-ring'

/** The complete answer as markdown; `[n]` markers become buttons that open source n. */
const StaticContent = memo(({ content, sources, onCitationClick }: {
  content: string
  sources?: SourceChunk[]
  onCitationClick?: (index: number, source: SourceChunk) => void
}) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm]}
    components={{
      p: ({ children }) => <p className="mb-4 last:mb-0">{children}</p>,
      strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
      ul: ({ children }) => <ul className="mb-4 list-disc space-y-1 pl-5 last:mb-0">{children}</ul>,
      ol: ({ children }) => <ol className="mb-4 list-decimal space-y-1 pl-5 last:mb-0">{children}</ol>,
      h1: ({ children }) => <h3 className="mb-2 mt-5 text-[16px] font-semibold">{children}</h3>,
      h2: ({ children }) => <h3 className="mb-2 mt-5 text-[16px] font-semibold">{children}</h3>,
      h3: ({ children }) => <h3 className="mb-2 mt-4 text-[15px] font-semibold">{children}</h3>,
      table: ({ children }) => (
        <div className="mb-4 overflow-x-auto"><table className="w-full border-collapse text-[13px]">{children}</table></div>
      ),
      th: ({ children }) => <th className="border-b px-2 py-1.5 text-left font-medium">{children}</th>,
      td: ({ children }) => <td className="border-b px-2 py-1.5">{children}</td>,
      a: ({ href, children }) => {
        if (href?.startsWith('#source-')) {
          const number = Number(href.slice('#source-'.length))
          const index = sources?.findIndex((source) => source.number === number) ?? -1
          if (sources && index >= 0 && onCitationClick) {
            return (
              <button
                type="button"
                onClick={(event) => {
                  event.preventDefault()
                  onCitationClick(index, sources[index])
                }}
                className={CITATION_CHIP}
                aria-label={`Xem nguồn ${number}`}
              >
                {children}
              </button>
            )
          }
        }
        return (
          <a href={href} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
            {children}
          </a>
        )
      },
      code: ({ className, children }) =>
        /language-/.test(className || '') ? (
          <pre className="my-4 overflow-x-auto rounded-lg bg-muted p-3 font-mono text-[13px]"><code>{children}</code></pre>
        ) : (
          <code className="rounded bg-muted px-1 py-0.5 font-mono text-[13px]">{children}</code>
        ),
    }}
  >
    {linkCitations(content, sources)}
  </ReactMarkdown>
))
StaticContent.displayName = 'StaticContent'

export function StreamingText({ content, isStreaming = false, className, sources, onCitationClick }: StreamingTextProps) {
  return (
    <div className={cn('text-foreground', className)}>
      {isStreaming ? (
        <StreamingContent content={content} />
      ) : (
        <StaticContent content={content} sources={sources} onCitationClick={onCitationClick} />
      )}
    </div>
  )
}
