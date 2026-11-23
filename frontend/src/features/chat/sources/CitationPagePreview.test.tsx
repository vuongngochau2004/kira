import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { CitationPagePreview, PREVIEW_ZOOM, highlightStyle } from '@/features/chat/sources/CitationPagePreview'

describe('highlightStyle', () => {
  it('converts a PDF-point bbox into percentages of the rendered image', () => {
    // A4 page 595×842 pt rendered at zoom 2 → 1190×1684 px
    expect(highlightStyle([59.5, 84.2, 297.5, 168.4], 2, { width: 1190, height: 1684 })).toEqual({
      left: '10%', top: '10%', width: '40%', height: '10%',
    })
  })
})

describe('CitationPagePreview', () => {
  it('requests each cited page and highlights only that page\'s boxes once it has loaded', () => {
    render(
      <CitationPagePreview
        documentId="doc-1"
        page={2}
        boxes={[
          { page: 2, bbox: [10, 10, 100, 30] },
          { page: 3, bbox: [10, 10, 100, 30] },
          { page: 2, bbox: [10, 40, 100, 60] },
        ]}
      />,
    )

    const images = screen.getAllByRole('img') as HTMLImageElement[]
    expect(images.map((image) => image.getAttribute('src'))).toEqual([
      `/api/v1/documents/doc-1/pages/2/image?zoom=${PREVIEW_ZOOM}`,
      `/api/v1/documents/doc-1/pages/3/image?zoom=${PREVIEW_ZOOM}`,
    ])
    expect(screen.queryAllByTestId('citation-highlight')).toHaveLength(0)

    Object.defineProperty(images[0], 'naturalWidth', { value: 893 })
    Object.defineProperty(images[0], 'naturalHeight', { value: 1263 })
    fireEvent.load(images[0])

    expect(screen.getAllByTestId('citation-highlight')).toHaveLength(2)
  })

  it('shows nothing for a citation without a page (DOCX, TXT)', () => {
    const { container } = render(<CitationPagePreview documentId="doc-1" boxes={[]} />)

    expect(container.firstChild).toBeNull()
  })
})
