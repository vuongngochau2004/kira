import { fileTypeStyle } from '@/features/documents/file-types'
import { cn } from '@/lib/utils'

/** Coloured icon tile for a file type; `compact` is the sidebar size. */
export function FileTypeIcon({ fileType, compact = false }: { fileType: string; compact?: boolean }) {
  const style = fileTypeStyle(fileType)
  const Icon = style.icon
  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-center border transition-transform duration-200 group-hover:scale-105',
        compact ? 'h-7 w-7 rounded-md' : 'h-10 w-10 rounded-lg',
        style.bgColor
      )}
    >
      <Icon className={cn(compact ? 'h-4 w-4' : 'h-5 w-5', style.color)} />
    </div>
  )
}
