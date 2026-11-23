import { forwardRef } from 'react'
import { cn } from '@/lib/utils'

/** A small square button holding one icon; `label` is required because there is no visible text. */
export const IconButton = forwardRef<HTMLButtonElement, React.ComponentProps<'button'> & { label: string; active?: boolean }>(
  ({ label, active = false, className, children, ...props }, ref) => (
    <button
      ref={ref}
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        'inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors',
        'hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring disabled:pointer-events-none disabled:opacity-40',
        '[&_svg]:size-4',
        active && 'bg-accent text-foreground',
        className
      )}
      {...props}
    >
      {children}
    </button>
  )
)
IconButton.displayName = 'IconButton'
