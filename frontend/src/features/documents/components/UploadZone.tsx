'use client'

import { useState } from 'react'
import { Upload } from 'lucide-react'
import { UPLOAD_ACCEPT, UPLOAD_TYPES } from '@/features/documents/file-types'
import { cn } from '@/lib/utils'

/** Drop area and file picker; hands every chosen file to `onFiles`. */
export function UploadZone({ hasDocuments, onFiles }: { hasDocuments: boolean; onFiles: (files: File[]) => void }) {
  const [isDragging, setIsDragging] = useState(false)

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault()
        setIsDragging(true)
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={(event) => {
        event.preventDefault()
        setIsDragging(false)
        onFiles(Array.from(event.dataTransfer.files))
      }}
      className={cn(
        'relative rounded-xl border-2 border-dashed p-6 text-center transition-all lg:p-8',
        isDragging ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50 hover:bg-muted/30'
      )}
    >
      <input
        type="file"
        id="file-upload"
        aria-label="Chọn tài liệu để tải lên"
        className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
        onChange={(event) => {
          onFiles(Array.from(event.target.files ?? []))
          event.target.value = ''
        }}
        accept={UPLOAD_ACCEPT}
        multiple
      />
      <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-primary/10">
        <Upload className={cn('h-6 w-6', isDragging ? 'text-primary' : 'text-muted-foreground')} />
      </div>
      <h3 className="mb-0.5 text-base font-semibold">
        {isDragging ? 'Thả file vào đây' : hasDocuments ? 'Tải thêm tài liệu' : 'Kéo thả file để tải lên'}
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">hoặc click để chọn file từ máy tính</p>
      <p className="text-[10px] leading-4 text-muted-foreground">
        {UPLOAD_TYPES.join(', ').toUpperCase()}. Tối đa 20 MB.
      </p>
    </div>
  )
}
