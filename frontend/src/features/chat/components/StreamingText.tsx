'use client'

import { memo, useEffect, useState } from 'react'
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

// Streaming component: plain text with smooth cursor animation
const StreamingContent = memo(({ content }: { content: string }) => {
  const [cursorVisible, setCursorVisible] = useState(true)

  // Smooth cursor blink
  useEffect(() => {
    const interval = setInterval(() => {
      setCursorVisible((v) => !v)
    }, 530) // Slightly offset from standard blink for organic feel
    return () => clearInterval(interval)
  }, [])

  return (
    <div className={cn(
      'whitespace-pre-wrap leading-relaxed text-foreground',
      'text-[15px] md:text-base'
    )}>
      {content}
      <span
        className={cn(
          'inline-block w-0.5 h-4 bg-primary ml-0.5 align-middle',
          'transition-opacity duration-200',
          cursorVisible ? 'opacity-100' : 'opacity-0'
        )}
        style={{
          animation: 'cursor-blink 1s step-end infinite',
        }}
      />
    </div>
  )
})
StreamingContent.displayName = 'StreamingContent'

// Static component: ReactMarkdown for rich formatting
const StaticContent = memo(({ content, sources, onCitationClick }: {
  content: string
  sources?: SourceChunk[]
  onCitationClick?: (index: number, source: SourceChunk) => void
}) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm]}
    components={{
      p: ({ children }) => <p className="mb-4 last:mb-0 leading-relaxed">{children}</p>,
      strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
      ul: ({ children }) => <ul className="list-disc pl-5 mb-4 space-y-1">{children}</ul>,
      ol: ({ children }) => <ol className="list-decimal pl-5 mb-4 space-y-1">{children}</ol>,
      li: ({ children }) => <li className="leading-relaxed">{children}</li>,
      h1: ({ children }) => <h1 className="text-2xl font-bold mt-6 mb-3 text-foreground">{children}</h1>,
      h2: ({ children }) => <h2 className="text-xl font-bold mt-5 mb-2.5 text-foreground">{children}</h2>,
      h3: ({ children }) => <h3 className="text-lg font-semibold mt-4 mb-2 text-foreground">{children}</h3>,
      a: ({ href, children }) => {
        if (href && href.startsWith('#source-')) {
          const number = parseInt(href.replace('#source-', ''), 10)
          const citationIndex = sources?.findIndex((source) => source.number === number) ?? -1
          if (sources && citationIndex >= 0 && onCitationClick) {
            return (
              <button
                type="button"
                onClick={(e) => {
                  e.preventDefault()
                  e.stopPropagation()
                  onCitationClick(citationIndex, sources[citationIndex])
                }}
                className={cn(
                  "inline-flex items-center justify-center rounded px-1.5 py-0.5 mx-0.5",
                  "bg-primary/15 hover:bg-primary/25 active:bg-primary/35 text-primary",
                  "text-xs font-semibold font-mono leading-none transition-colors duration-150",
                  "border border-primary/20 hover:border-primary/30 align-middle shrink-0",
                  "cursor-pointer"
                )}
                style={{ verticalAlign: 'baseline', position: 'relative', top: '-1px' }}
                title="Xem nguồn"
              >
                {children}
              </button>
            )
          }
        }
        return (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary hover:underline"
          >
            {children}
          </a>
        )
      },
      code: ({ className, children }) => {
        const match = /language-(\w+)/.exec(className || '')
        return match ? (
          <pre className="bg-muted p-4 rounded-xl overflow-x-auto text-sm my-4 font-mono">
            <code>{children}</code>
          </pre>
        ) : (
          <code className="bg-muted px-1.5 py-0.5 rounded text-sm font-mono">{children}</code>
        )
      }
    }}
  >
    {linkCitations(content, sources)}
  </ReactMarkdown>
))
StaticContent.displayName = 'StaticContent'

/**
 * StreamingText component that switches between plain text and ReactMarkdown
 * - During streaming: plain text with smooth cursor animation (real-time updates)
 * - When complete: ReactMarkdown with rich formatting
 */
export function StreamingText({
  content,
  isStreaming = false,
  className,
  sources,
  onCitationClick
}: StreamingTextProps) {
  return (
    <div className={cn('prose dark:prose-invert max-w-none', className)}>
      {isStreaming ? (
        <StreamingContent content={content} />
      ) : (
        <StaticContent
          content={content}
          sources={sources}
          onCitationClick={onCitationClick}
        />
      )}
    </div>
  )
}
