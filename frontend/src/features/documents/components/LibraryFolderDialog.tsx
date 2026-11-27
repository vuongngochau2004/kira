'use client'

import { useState } from 'react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { buttonVariants } from '@/components/ui/button'
import { documentsAPI, type Document, type DocumentFolder } from '@/features/documents/api'

interface Props {
  folders: DocumentFolder[]
  documents: Document[]
  onCreated: (folder: DocumentFolder) => void
  onSaved: () => void
  onClose: () => void
}

export function LibraryFolderDialog({ folders, documents, onCreated, onSaved, onClose }: Props) {
  const moving = documents.length > 0
  const [destination, setDestination] = useState(moving ? 'choose' : 'new')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const creating = destination === 'new'
  const valid = creating ? Boolean(name.trim()) : destination !== 'choose' && documents.some((doc) => (doc.folder_id ?? '') !== destination)
  async function save() {
    if (busy || !valid) return
    setBusy(true)
    setError('')
    try {
      let folderId = destination || null
      if (creating) {
        const folder = await documentsAPI.createFolder(name.trim())
        folderId = folder.id
        onCreated(folder)
        setDestination(folder.id)
      }
      if (moving) await documentsAPI.move(documents.map((doc) => doc.id), folderId)
      onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể lưu thay đổi.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="sm:max-w-md" showCloseButton={false}>
        <DialogTitle>{moving ? `Chuyển ${documents.length} tệp` : 'Tạo thư mục'}</DialogTitle>
        <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); void save() }}>
          {moving && <label className="grid gap-2 text-sm">Chuyển đến
            <select value={destination} onChange={(event) => setDestination(event.target.value)} disabled={busy} className="h-11 rounded-lg border bg-background px-3 text-base">
              <option value="choose" disabled>Chọn thư mục…</option>
              <option value="">Không thuộc thư mục</option>
              {folders.map((folder) => <option key={folder.id} value={folder.id}>{folder.name}</option>)}
              <option value="new">Tạo thư mục mới…</option>
            </select>
          </label>}
          {creating && <label className="grid gap-2 text-sm">Tên thư mục
            <input autoFocus disabled={busy} maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="Ví dụ: Dự án quý IV" className="h-11 rounded-lg border bg-background px-3 text-base" />
          </label>}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className={buttonVariants({ variant: 'ghost' })} onClick={onClose} disabled={busy}>Huỷ</button>
            <button type="submit" disabled={busy || !valid} className={buttonVariants()}>{busy ? 'Đang lưu…' : moving ? 'Chuyển tệp' : 'Tạo thư mục'}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
