'use client'

import { Download, Eye, Layers, MoreHorizontal, RotateCw, Square, Trash2 } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { Document } from '@/features/documents/api'
import { opensAsDownload } from '@/features/documents/file-types'
import { canReprocess, isBusy } from '@/features/documents/status'

export interface DocumentActionHandlers {
  onOpen: (doc: Document) => void
  onTogglePages: (doc: Document) => void
  onReprocess: (doc: Document) => void
  onCancel: (doc: Document) => void
  onDelete: (doc: Document) => void
}

/** ⋯ menu of a document row; only the actions its state allows. */
export function DocumentActions({ doc, pagesOpen, ...handlers }: { doc: Document; pagesOpen: boolean } & DocumentActionHandlers) {
  const busy = isBusy(doc)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Thao tác với ${doc.filename}`}
        className="flex size-11 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:bg-accent data-[state=open]:bg-accent"
      >
        <MoreHorizontal className="size-4" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {doc.status !== 'cancelled' && (
          <DropdownMenuItem onAction={() => handlers.onOpen(doc)}>
            {opensAsDownload(doc.file_type) ? <Download aria-hidden="true" /> : <Eye aria-hidden="true" />}
            {opensAsDownload(doc.file_type) ? 'Tải xuống' : 'Xem'}
          </DropdownMenuItem>
        )}
        {!!doc.page_count && (
          <DropdownMenuItem onAction={() => handlers.onTogglePages(doc)}>
            <Layers aria-hidden="true" />
            {pagesOpen ? 'Ẩn chi tiết trang' : 'Chi tiết trang'}
          </DropdownMenuItem>
        )}
        {canReprocess(doc) && (
          <DropdownMenuItem onAction={() => handlers.onReprocess(doc)}>
            <RotateCw aria-hidden="true" />
            Xử lý lại
          </DropdownMenuItem>
        )}
        {busy && (
          <DropdownMenuItem onAction={() => handlers.onCancel(doc)}>
            <Square aria-hidden="true" />
            Dừng xử lý
          </DropdownMenuItem>
        )}
        {!busy && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem destructive onAction={() => handlers.onDelete(doc)}>
              <Trash2 aria-hidden="true" />
              Xoá
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
