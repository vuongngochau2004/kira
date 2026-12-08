'use client'

import { useState } from 'react'
import { Check, ChevronRight, Loader2, X } from 'lucide-react'
import type { TurnStep } from '@/features/chat/turn-trace'
import { cn } from '@/lib/utils'

function StepIcon({ state }: { state: TurnStep['state'] }) {
  if (state === 'running') return <Loader2 className="size-3.5 animate-spin" aria-label="Đang chạy" />
  if (state === 'failed') return <X className="size-3.5 text-destructive" aria-label="Không thành công" />
  return <Check className="size-3.5" aria-label="Xong" />
}

function StepList({ steps }: { steps: TurnStep[] }) {
  return (
    <ol className="space-y-1 border-l pl-3">
      {steps.map((step, index) => (
        <li key={index} className="flex items-start gap-2 text-[13px]">
          <span className="mt-[3px] shrink-0 text-muted-foreground"><StepIcon state={step.state} /></span>
          <span className="min-w-0 break-words">
            <span className={cn(step.state === 'failed' && 'text-destructive')}>{step.label}</span>
            {step.detail && <span className="text-muted-foreground"> · {step.detail}</span>}
          </span>
        </li>
      ))}
    </ol>
  )
}

/**
 * The tool calls of a turn, like the work log of Claude or Codex: listed live while the answer is
 * made, then folded into one line. A turn with a failed step stays open so the user sees where.
 */
export function TurnSteps({ steps, live }: { steps: TurnStep[]; live: boolean }) {
  const failed = steps.filter((step) => step.state === 'failed').length
  const [open, setOpen] = useState(failed > 0)
  if (live) return <StepList steps={steps} />
  return (
    <div className="space-y-1.5">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground"
      >
        <ChevronRight className={cn('size-3.5 transition-transform', open && 'rotate-90')} aria-hidden="true" />
        Đã thực hiện {steps.length} bước
        {failed > 0 && <span className="text-destructive"> · {failed} bước không thành công</span>}
      </button>
      {open && <StepList steps={steps} />}
    </div>
  )
}
