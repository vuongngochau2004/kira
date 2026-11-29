'use client'

import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import { ArrowUp, Square } from 'lucide-react'
import { cn } from '@/lib/utils'

const MAX_HEIGHT_PX = 200

interface ChatInputProps {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  isLoading: boolean
  onStop?: () => void
  autoFocus?: boolean
  placeholder?: string
  /** Above the text, e.g. the selected sources */
  header?: React.ReactNode
  /** Left of the send button, e.g. the + menu */
  controls?: React.ReactNode
  uploadPending?: boolean
}

/** The question box: Enter sends, Shift+Enter breaks the line; while answering the button stops it. */
export const ChatInput = forwardRef<HTMLTextAreaElement, ChatInputProps>(
  ({ value, onChange, onSubmit, isLoading, onStop, autoFocus = false, placeholder = 'Nhắn tin cho Kira…', header, controls, uploadPending = false }, ref) => {
    const textareaRef = useRef<HTMLTextAreaElement>(null)
    useImperativeHandle(ref, () => textareaRef.current as HTMLTextAreaElement)

    // Grow with the text up to MAX_HEIGHT_PX, then scroll.
    useEffect(() => {
      const textarea = textareaRef.current
      if (!textarea) return
      textarea.style.height = 'auto'
      textarea.style.height = `${Math.min(textarea.scrollHeight, MAX_HEIGHT_PX)}px`
    }, [value])

    const label = isLoading ? 'Dừng trả lời' : 'Gửi câu hỏi'
    return (
      <form
        onSubmit={(event) => {
          event.preventDefault()
          onSubmit()
        }}
        className="rounded-[26px] border border-input bg-background p-2.5 text-left shadow-[0_4px_22px_-8px_rgba(0,0,0,0.15)] transition-colors focus-within:border-ring dark:bg-card"
      >
        {header}
        <textarea
          ref={textareaRef}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              onSubmit()
            }
          }}
          placeholder={placeholder}
          aria-label="Câu hỏi"
          rows={1}
          autoFocus={autoFocus}
          disabled={isLoading}
          className="block min-h-11 w-full resize-none bg-transparent px-3 py-2 text-base leading-7 outline-none placeholder:text-muted-foreground disabled:opacity-60"
        />
        <div className="flex items-end justify-between gap-3">
          <div className="min-w-0 flex-1">{controls}</div>
          <button
            type={isLoading ? 'button' : 'submit'}
            onClick={isLoading ? onStop : undefined}
            disabled={!isLoading && (uploadPending || !value.trim())}
            aria-label={label}
            title={label}
            className={cn(
              'flex size-11 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground transition-colors',
              'hover:bg-primary/85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
              'disabled:bg-accent disabled:text-muted-foreground'
            )}
          >
            {isLoading ? <Square className="size-3.5 fill-current" aria-hidden="true" /> : <ArrowUp className="size-5" strokeWidth={2.25} aria-hidden="true" />}
          </button>
        </div>
      </form>
    )
  }
)
ChatInput.displayName = 'ChatInput'
