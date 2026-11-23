import { describe, expect, it } from 'vitest'
import { fileExtension, formatElapsedTime, formatFileSize, opensAsDownload, parseDocumentTime, uploadProblem } from '@/features/documents/file-types'

describe('upload rules', () => {
  it('accepts only the types and size the backend ingests', () => {
    expect(uploadProblem({ name: 'Quyết định.PDF', size: 1024 })).toBeNull()
    expect(uploadProblem({ name: 'notes.md', size: 10 })).toBeNull()
    expect(uploadProblem({ name: 'slides.pptx', size: 10 })).toContain('không được hỗ trợ')
    expect(uploadProblem({ name: 'scan.png', size: 10 })).toContain('không được hỗ trợ')
    expect(uploadProblem({ name: 'big.pdf', size: 21 * 1024 * 1024 })).toContain('20 MB')
  })
})

describe('file helpers', () => {
  it('formats and parses', () => {
    expect(fileExtension('a.b.DOCX')).toBe('docx')
    expect(fileExtension('README')).toBe('')
    expect(opensAsDownload('DOCX')).toBe(true)
    expect(opensAsDownload('pdf')).toBe(false)
    expect(formatFileSize(1536)).toBe('1.5 KB')
    expect(formatElapsedTime(125)).toBe('2m 5s')
    expect(parseDocumentTime('2026-11-23T08:00:00')).toBe(Date.UTC(2026, 10, 23, 8))
    expect(parseDocumentTime('garbage')).toBeNull()
  })
})
