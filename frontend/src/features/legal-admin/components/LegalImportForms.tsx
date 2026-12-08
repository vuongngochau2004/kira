'use client'

import { useState } from 'react'
import { buttonVariants } from '@/components/ui/button'
import { legalAdminAPI, parseUrls, VALIDITY_LABELS, type ImportResult, type Validity } from '@/features/legal-admin/api'
import { UPLOAD_ACCEPT, uploadProblem } from '@/features/documents/file-types'

const field = 'h-9 w-full rounded-md border bg-background px-3 text-sm outline-none focus-visible:border-ring'

/** Paste vbpl.vn document pages; the worker fetches, parses and indexes each one. */
export function ImportByUrl({ onQueued }: { onQueued: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [refused, setRefused] = useState<ImportResult[]>([])
  const [error, setError] = useState<string | null>(null)
  const urls = parseUrls(text)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!urls.length) return
    setBusy(true)
    setError(null)
    try {
      const results = await legalAdminAPI.importUrls(urls.slice(0, 20))
      setRefused(results.filter((result) => result.error))
      setText(results.filter((result) => result.error).map((result) => result.url).join('\n'))
      onQueued()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không gửi được yêu cầu.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <label htmlFor="legal-urls" className="text-[13px] font-medium">Nạp văn bản từ vbpl.vn</label>
      <textarea
        id="legal-urls"
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={3}
        placeholder="https://vbpl.vn/van-ban/chi-tiet/139264 (mỗi dòng một URL, tối đa 20)"
        className="w-full rounded-md border bg-background px-3 py-2 font-mono text-[13px] outline-none focus-visible:border-ring"
      />
      <div className="flex items-center gap-3">
        <button type="submit" disabled={busy || !urls.length} className={buttonVariants({ size: 'sm' })}>
          {busy ? 'Đang gửi…' : `Nạp ${urls.length || ''} văn bản`}
        </button>
        {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      </div>
      {refused.length > 0 && (
        <ul role="alert" className="space-y-0.5 text-xs text-destructive">
          {refused.map((item) => <li key={item.url}>{item.url}: {item.error}</li>)}
        </ul>
      )}
    </form>
  )
}

/** A legal document vbpl.vn cannot serve: the file plus the metadata the admin enters. */
export function UploadLegalFile({ onQueued }: { onQueued: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const file = data.get('file')
    if (!(file instanceof File) || !file.name) return
    const problem = uploadProblem(file)
    if (problem) {
      setError(problem)
      return
    }
    setBusy(true)
    setError(null)
    try {
      await legalAdminAPI.upload(file, {
        number: String(data.get('number') || ''),
        title: String(data.get('title') || ''),
        doc_type: String(data.get('doc_type') || ''),
        agency: String(data.get('agency') || ''),
        issued: String(data.get('issued') || ''),
        effective_from: String(data.get('effective_from') || ''),
        validity: String(data.get('validity') || 'CHL') as Validity,
      })
      form.reset()
      onQueued()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không tải được tệp.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="rounded-md border px-3 py-2">
      <summary className="cursor-pointer text-[13px] font-medium">Tải tệp văn bản lên (khi vbpl.vn không có toàn văn)</summary>
      <form onSubmit={submit} className="mt-3 grid gap-2 sm:grid-cols-2">
        <input name="file" type="file" accept={UPLOAD_ACCEPT} required aria-label="Tệp văn bản" className="text-sm sm:col-span-2" />
        <input name="number" required placeholder="Số hiệu, ví dụ 145/2020/NĐ-CP" aria-label="Số hiệu" className={field} />
        <input name="title" required placeholder="Tên văn bản" aria-label="Tên văn bản" className={field} />
        <input name="doc_type" placeholder="Loại văn bản" aria-label="Loại văn bản" className={field} />
        <input name="agency" placeholder="Cơ quan ban hành" aria-label="Cơ quan ban hành" className={field} />
        <label className="text-xs text-muted-foreground">Ngày ban hành<input name="issued" type="date" className={field} /></label>
        <label className="text-xs text-muted-foreground">Ngày hiệu lực<input name="effective_from" type="date" className={field} /></label>
        <select name="validity" defaultValue="CHL" aria-label="Tình trạng hiệu lực" className={field}>
          {Object.entries(VALIDITY_LABELS).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
        </select>
        <div className="flex items-center gap-3">
          <button type="submit" disabled={busy} className={buttonVariants({ size: 'sm' })}>{busy ? 'Đang tải…' : 'Tải lên'}</button>
          {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
        </div>
      </form>
    </details>
  )
}
