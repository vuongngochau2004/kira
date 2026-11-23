import { cn } from '@/lib/utils'

/** The KIRA mark: a monochrome tile with a K. */
export function LogoMark({ size = 20, className }: { size?: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn('inline-flex shrink-0 items-center justify-center rounded-[5px] bg-foreground font-mono font-medium text-background', className)}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.55) }}
    >
      K
    </span>
  )
}
