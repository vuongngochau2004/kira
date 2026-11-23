import { cn } from '@/lib/utils'

export function LogoMark({ size = 20, className }: { size?: number; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      className={cn('shrink-0 text-foreground', className)}
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="currentColor"
    >
      <path d="m8 18 28-11 20 8-28 11zm0 14 28-11 20 8-15 6-11-4-13 5zm0 14 28-11 20 8-28 11z" />
    </svg>
  )
}
