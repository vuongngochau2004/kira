import { describe, expect, it } from 'vitest'
import { readAnswerParts } from '@/features/chat/answer-parts'
import { toMermaid, type SavedDiagram } from '@/features/chat/diagram'

const graph = {
  title: 'Duyệt đề nghị',
  nodes: [
    { id: 'untrusted one', kind: 'decision' as const, label: 'Duyệt? <chờ>' },
    { id: 'finish', kind: 'step' as const, label: 'Ghi nhận' },
  ],
  edges: [
    { from: 'untrusted one', to: 'finish', label: 'Đồng ý' },
    { from: 'untrusted one', to: 'untrusted one', label: 'Sửa | rồi gửi' },
  ],
}
const diagram: SavedDiagram = {
  schema_version: 1,
  version_id: '77337b60-9d83-42cf-add3-7d51c2518407',
  parent_version_id: null,
  graph,
  source_refs: [],
}

describe('typed process diagrams', () => {
  it('generates the flowchart from literal labels and synthetic IDs', () => {
    const source = toMermaid(graph)
    expect(source).toContain('n0 -->|"Đồng ý"| n1')
    expect(source).toContain('n0 -->|"Sửa #124; rồi gửi"| n0')
    expect(source).not.toContain('untrusted one')
    expect(source).not.toContain('<chờ>')
  })

  it('renders an admitted result and preserves plain fallback when its graph is invalid', () => {
    const part = { plugin: 'facility__workflow', status: 'success', text: 'Dàn ý', diagram }
    expect(readAnswerParts(2, [part], part.text)?.[0].diagram).toEqual(diagram)
    const invalid = { ...diagram, graph: { ...graph, nodes: [] } }
    expect(readAnswerParts(2, [{ ...part, diagram: invalid }], part.text)?.[0]).toMatchObject({
      text: 'Dàn ý', format: 'text', previewUnavailable: true,
    })
    expect(readAnswerParts(1, [part], part.text)?.[0].diagram).toBeUndefined()
  })
})
