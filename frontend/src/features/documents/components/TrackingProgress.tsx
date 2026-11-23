'use client'

import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react'
import { formatElapsedTime } from '@/features/documents/file-types'
import type { TrackingStep, TrackingStepState } from '@/features/documents/tracking'
import { cn } from '@/lib/utils'

function StepDot({ label, state }: { label: string; state: TrackingStepState }) {
  return (
    <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
      <span
        className={cn(
          'flex h-4 w-4 items-center justify-center rounded-full border',
          state === 'done' && 'border-emerald-500 bg-emerald-500 text-white',
          state === 'active' && 'border-amber-500 bg-amber-500/10 text-amber-600 dark:text-amber-400',
          state === 'failed' && 'border-rose-500 bg-rose-500 text-white',
          state === 'pending' && 'border-border bg-background'
        )}
      >
        {state === 'done' && <CheckCircle2 className="h-3 w-3" />}
        {state === 'failed' && <AlertCircle className="h-3 w-3" />}
        {state === 'active' && <Loader2 className="h-3 w-3 animate-spin" />}
      </span>
      <span className={cn(state === 'active' && 'font-medium text-foreground')}>{label}</span>
    </div>
  )
}

interface TrackingProgressProps {
  label: string
  tone: string
  steps: TrackingStep[]
  /** Classes of the filled part of the bar (width, colour, animation) */
  bar: string
  track?: string
  elapsedSeconds?: number
  /** Shown on the right instead of the elapsed time */
  note?: string
}

/** Status line, progress bar and the upload -> read -> ready steps of one document. */
export function TrackingProgress({ label, tone, steps, bar, track, elapsedSeconds = 0, note }: TrackingProgressProps) {
  const aside = note ?? (elapsedSeconds > 0 ? formatElapsedTime(elapsedSeconds) : null)
  return (
    <div className="space-y-2 border-t pt-3">
      <div className="flex items-center justify-between gap-3">
        <p className={cn('truncate text-xs font-medium', tone)}>{label}</p>
        {aside && <span className="shrink-0 text-[11px] text-muted-foreground">{aside}</span>}
      </div>
      <div aria-hidden="true" className={cn('h-1.5 overflow-hidden rounded-full bg-muted', track)}>
        <div className={cn('h-full rounded-full', bar)} />
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {steps.map((step) => (
          <StepDot key={step.label} label={step.label} state={step.state} />
        ))}
      </div>
    </div>
  )
}
