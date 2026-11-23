'use client'

import { forwardRef } from 'react'
import { Send, Square, X } from 'lucide-react'
import { cn } from '@/lib/utils'

interface ChatInputProps {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  isLoading: boolean
  onStop?: () => void
  /** Shown (as an X in the empty box) when the conversation has messages */
  onNewChat?: () => void
}

/** The question box: Enter sends, Shift+Enter breaks the line; while answering the button stops it. */
export const ChatInput = forwardRef<HTMLTextAreaElement, ChatInputProps>(
  ({ value, onChange, onSubmit, isLoading, onStop, onNewChat }, ref) => {
    const label = isLoading ? 'Dừng sinh câu trả lời' : 'Gửi tin nhắn'
    return (
      <div className="shrink-0 bg-background pb-4">
        <div className="mx-auto max-w-3xl px-4">
          <form
            className="relative"
            onSubmit={(event) => {
              event.preventDefault()
              onSubmit()
            }}
          >
            <div
              className={cn(
                'flex items-center gap-2 rounded-2xl border border-border/50 bg-card/80 p-2 shadow-lg shadow-primary/5 backdrop-blur-sm',
                'transition-all duration-200 ease-out hover:border-primary/20',
                'focus-within:border-primary/40 focus-within:ring-2 focus-within:ring-primary/20'
              )}
            >
              <div className="relative flex-1">
                <textarea
                  ref={ref}
                  value={value}
                  onChange={(event) => onChange(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey) {
                      event.preventDefault()
                      onSubmit()
                    }
                  }}
                  placeholder="Hỏi tôi bất cứ điều gì..."
                  aria-label="Nhập tin nhắn"
                  rows={1}
                  className={cn(
                    'custom-scrollbar max-h-32 w-full resize-none overflow-y-auto border-0 bg-transparent',
                    'px-3 py-2.5 pr-10 text-sm placeholder:text-muted-foreground/60',
                    'focus:outline-none focus:ring-0 disabled:cursor-not-allowed disabled:opacity-50'
                  )}
                  disabled={isLoading}
                  style={{ minHeight: '40px' }}
                />
                {/* Leaves this conversation (kept in history) and starts a fresh one. */}
                {onNewChat && value.length === 0 && (
                  <button
                    type="button"
                    onClick={onNewChat}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-muted-foreground/60 transition-colors hover:bg-muted/50 hover:text-muted-foreground"
                    title="Cuộc trò chuyện mới"
                    aria-label="Cuộc trò chuyện mới"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>

              <button
                type={isLoading ? 'button' : 'submit'}
                onClick={isLoading ? onStop : undefined}
                disabled={!isLoading && !value.trim()}
                className={cn(
                  'flex h-10 shrink-0 items-center justify-center gap-2 rounded-xl px-4',
                  'bg-primary text-sm font-medium text-primary-foreground shadow-md shadow-primary/20',
                  'transition-all duration-150 ease-out hover:scale-105 hover:bg-primary/90 hover:shadow-lg hover:shadow-primary/30 active:scale-95',
                  'disabled:cursor-not-allowed disabled:opacity-40 disabled:shadow-md disabled:hover:scale-100'
                )}
                title={label}
                aria-label={label}
              >
                {isLoading ? <Square className="h-4 w-4 fill-current" /> : <Send className="h-4 w-4" />}
              </button>
            </div>

            <div className="mt-2 flex items-center justify-center gap-4 text-xs text-muted-foreground/60">
              <span className="flex items-center gap-1">
                <kbd className="rounded bg-muted/80 px-1.5 py-0.5 font-mono">Enter</kbd> để gửi
              </span>
              <span className="flex items-center gap-1">
                <kbd className="rounded bg-muted/80 px-1.5 py-0.5 font-mono">Shift + Enter</kbd> để xuống dòng
              </span>
            </div>
          </form>
        </div>
      </div>
    )
  }
)
ChatInput.displayName = 'ChatInput'
