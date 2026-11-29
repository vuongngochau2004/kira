import { describe, expect, it } from 'vitest'
import { fileExtension, opensAsDownload, uploadProblem } from '@/features/documents/file-types'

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
  })
})
