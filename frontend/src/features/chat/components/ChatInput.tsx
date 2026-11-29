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
  controls?: React.ReactNode
  uploadPending?: boolean
}

/** The question box: Enter sends, Shift+Enter breaks the line; while answering the button stops it. */
export const ChatInput = forwardRef<HTMLTextAreaElement, ChatInputProps>(
  ({ value, onChange, onSubmit, isLoading, onStop, autoFocus = false, placeholder = 'Nhập câu hỏi…', controls, uploadPending = false }, ref) => {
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
        className="flex flex-col gap-2 rounded-xl border border-input bg-card px-3.5 pb-2.5 pt-3 transition-colors focus-within:border-ring"
      >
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
          className="min-h-6 resize-none bg-transparent text-[15px] leading-6 outline-none placeholder:text-muted-foreground disabled:opacity-60"
        />
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1">{controls}</div>
          <button
            type={isLoading ? 'button' : 'submit'}
            onClick={isLoading ? onStop : undefined}
            disabled={!isLoading && (uploadPending || !value.trim())}
            aria-label={label}
            title={label}
            className={cn(
              'flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-opacity',
              'hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
              'disabled:bg-accent disabled:text-muted-foreground'
            )}
          >
            {isLoading ? <Square className="size-2.5 fill-current" aria-hidden="true" /> : <ArrowUp className="size-4" strokeWidth={2.25} aria-hidden="true" />}
          </button>
        </div>
      </form>
    )
  }
)
ChatInput.displayName = 'ChatInput'
