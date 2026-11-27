'use client'

import { useRef, useState } from 'react'
import { useQueries, useQueryClient } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI, type Document } from '@/features/documents/api'
import { uploadProblem } from '@/features/documents/file-types'
import { documentKey } from '@/features/documents/hooks/use-document-list'
import { isBusy, processingLabel } from '@/features/documents/status'

interface Attachment {
  key: number
  filename: string
  document?: Document
  error?: string
}

export function useDocumentsUpload() {
  const [files, setFiles] = useState<Attachment[]>([])
  const [notice, setNotice] = useState('')
  const sequence = useRef(0)
  const controllers = useRef(new Map<number, AbortController>())
  const owner = useAuthStore((state) => state.user?.id)
  const cache = useQueryClient()
  const uploaded = files.flatMap((file) => file.document ?? [])
  const statuses = useQueries({
    queries: uploaded.map((doc) => ({
      queryKey: ['document-status', owner, doc.id],
      queryFn: () => documentsAPI.get(doc.id),
      initialData: doc,
      enabled: isBusy(doc),
      staleTime: 0,
      refetchInterval: (query: { state: { data?: Document } }) => query.state.data && isBusy(query.state.data) ? 4000 : false,
    })),
  })
  const statusById = new Map(uploaded.map((doc, index) => [doc.id, statuses[index]]))


  function patch(key: number, change: Partial<Attachment>) {
    setFiles((current) => current.map((file) => file.key === key ? { ...file, ...change } : file))
  }

  async function upload(file: File) {
    const key = ++sequence.current
    const error = uploadProblem(file) ?? undefined
    setFiles((current) => [...current, { key, filename: file.name, error }])
    if (error) return
    const controller = new AbortController()
    controllers.current.set(key, controller)
    try {
      const document = await documentsAPI.upload(file, controller.signal)
      patch(key, { document })
      cache.setQueryData<Document[]>(documentKey(owner), (old) =>
        old ? [document, ...old.filter((doc) => doc.id !== document.id)] : old
      )
    } catch (err) {
      if (!controller.signal.aborted) patch(key, { error: err instanceof Error ? err.message : 'Tải tệp thất bại.' })
    } finally {
      controllers.current.delete(key)
      void cache.invalidateQueries({ queryKey: documentKey(owner) })
    }
  }

  const attachments = files.map((file) => {
    const status = file.document && statusById.get(file.document.id)
    const doc = status?.data ?? file.document
    const error = file.error || status?.error?.message || (doc?.status === 'failed' ? doc.error_message || 'Xử lý thất bại' : undefined)
    const ready = doc?.status === 'completed'
    const label = error || (ready ? 'Sẵn sàng' : doc?.status === 'cancelled' ? 'Đã dừng' : doc ? processingLabel(doc) : 'Đang tải lên')
    return { ...file, id: doc?.id, label, ready, error }
  })

  return {
    attachments, notice,
    add(filesToAdd: File[]) {
      if (files.length + filesToAdd.length > 10) {
        setNotice('Mỗi tin nhắn đính kèm tối đa 10 tệp.')
        return
      }
      setNotice('')
      filesToAdd.forEach((file) => void upload(file))
    },
    remove(key: number) {
      controllers.current.get(key)?.abort()
      setFiles((current) => current.filter((file) => file.key !== key))
      setNotice('')
    },
    clear() { setFiles([]); setNotice('') },
  }
}
