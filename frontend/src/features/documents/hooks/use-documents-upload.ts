'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useAuthStore } from '@/features/auth/store'
import { documentsAPI, type Document } from '@/features/documents/api'
import { fileExtension } from '@/features/documents/file-types'
import { DOCUMENTS_KEY } from '@/features/documents/hooks/use-document-list'

/** A file still being sent to the server (it has no document row yet). */
export interface ActiveUpload {
  filename: string
  file_size: number
  file_type: string
  started_at: number
}

const POLL_INTERVAL_MS = 4000

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  const next = { ...record }
  delete next[key]
  return next
}

/** The user's documents, uploads in flight, and the actions on them. Polls while anything is processing. */
export function useDocumentsUpload() {
  const { isAuthenticated } = useAuthStore()
  const [mounted, setMounted] = useState(false)
  const [documents, setDocuments] = useState<Document[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeUploads, setActiveUploads] = useState<Record<string, ActiveUpload>>({})
  const uploadControllers = useRef<Record<string, AbortController>>({})
  const queryClient = useQueryClient()

  useEffect(() => setMounted(true), [])

  // The sidebar count and the command palette read the shared list (after the first load, so they
  // never flash an empty list).
  const loadedRef = useRef(false)
  useEffect(() => {
    if (loadedRef.current) queryClient.setQueryData(DOCUMENTS_KEY, documents)
  }, [documents, queryClient])

  const loadDocuments = useCallback(async () => {
    setIsLoading(true)
    setError(null)
    try {
      setDocuments((await documentsAPI.list()) || [])
      loadedRef.current = true
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể tải danh sách tài liệu')
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    if (mounted && isAuthenticated) loadDocuments()
    else setDocuments([])
  }, [mounted, isAuthenticated, loadDocuments])

  const uploading = Object.keys(activeUploads).length > 0
  const processing = documents.some((doc) => doc.status === 'uploading' || doc.status === 'processing')
  useEffect(() => {
    if (!mounted || !isAuthenticated || (!processing && !uploading)) return
    const interval = setInterval(loadDocuments, POLL_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [mounted, isAuthenticated, processing, uploading, loadDocuments])

  const forgetUpload = useCallback((filename: string) => {
    delete uploadControllers.current[filename]
    setActiveUploads((prev) => without(prev, filename))
  }, [])

  const uploadDocument = useCallback(async (file: File): Promise<Document> => {
    if (uploadControllers.current[file.name]) {
      const message = `Tệp ${file.name} đang được tải lên. Vui lòng đợi hoàn tất.`
      setError(message)
      throw new Error(message)
    }
    setError(null)
    const controller = new AbortController()
    uploadControllers.current[file.name] = controller
    setActiveUploads((prev) => ({
      ...prev,
      [file.name]: {
        filename: file.name,
        file_size: file.size,
        file_type: fileExtension(file.name) || 'file',
        started_at: Date.now(),
      },
    }))

    try {
      const doc = await documentsAPI.upload(file, controller.signal)
      setDocuments((prev) => [doc, ...prev])
      return doc
    } catch (err) {
      if (!(err instanceof Error && err.name === 'AbortError')) {
        setError(err instanceof Error ? err.message : `Không thể tải lên ${file.name}`)
      }
      throw err
    } finally {
      forgetUpload(file.name)
    }
  }, [forgetUpload])

  const cancelUpload = useCallback((filename: string) => {
    uploadControllers.current[filename]?.abort()
    forgetUpload(filename)
  }, [forgetUpload])

  const deleteDocument = useCallback(async (id: string) => {
    setError(null)
    try {
      await documentsAPI.delete(id)
      setDocuments((prev) => prev.filter((doc) => doc.id !== id))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể xoá tài liệu')
      throw err
    }
  }, [])

  const cancelDocument = useCallback(async (id: string) => {
    setError(null)
    try {
      await documentsAPI.cancel(id)
      setDocuments((prev) => prev.map((doc) => (doc.id === id
        ? { ...doc, status: 'cancelled', error_message: 'Processing cancelled by user', updated_at: new Date().toISOString() }
        : doc
      )))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể dừng xử lý tài liệu')
      throw err
    }
  }, [])

  const isUploading = useCallback((filename: string) => filename in activeUploads, [activeUploads])

  return {
    documents,
    isLoading,
    error,
    uploadDocument,
    cancelUpload,
    cancelDocument,
    deleteDocument,
    isUploading,
    refetch: loadDocuments,
    activeUploads,
  }
}
