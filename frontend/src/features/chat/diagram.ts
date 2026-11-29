import { z } from 'zod'

const nodeSchema = z.object({
  id: z.string().trim().min(1).max(48),
  kind: z.enum(['step', 'decision']),
  label: z.string().trim().min(1).max(120),
})

const edgeSchema = z.object({
  from: nodeSchema.shape.id,
  to: nodeSchema.shape.id,
  label: z.string().trim().min(1).max(100).nullish(),
})

const graphSchema = z.object({
  title: z.string().trim().min(1).max(120),
  nodes: z.array(nodeSchema).min(1).max(40),
  edges: z.array(edgeSchema).max(80),
}).refine(({ nodes, edges }) => {
  const ids = new Set(nodes.map((node) => node.id))
  return ids.size === nodes.length && edges.every((edge) => ids.has(edge.from) && ids.has(edge.to))
})

export const savedDiagramSchema = z.object({
  schema_version: z.literal(1),
  version_id: z.uuid(),
  parent_version_id: z.uuid().nullish(),
  graph: graphSchema,
  source_refs: z.array(z.object({
    document_id: z.uuid(),
    filename: z.string().max(255),
    snapshot: z.string().regex(/^[0-9a-f]{64}$/),
    range: z.object({
      unit: z.enum(['page', 'block']),
      start: z.number().int().min(1),
      end: z.number().int().min(1),
    }).refine(({ start, end }) => start <= end),
  })).max(16),
})

export type SavedDiagram = z.infer<typeof savedDiagramSchema>
export type DiagramGraph = z.infer<typeof graphSchema>

function label(text: string): string {
  // Mermaid's decimal entities keep punctuation inside literal labels.
  return text.replace(/[^\p{L}\p{M}\p{N} ]/gu, (char) => `#${char.codePointAt(0)};`)
}

export function toMermaid(graph: DiagramGraph): string {
  const ids = new Map(graph.nodes.map((node, index) => [node.id, `n${index}`]))
  const nodes = graph.nodes.map((node) => node.kind === 'decision'
    ? `  ${ids.get(node.id)}{"${label(node.label)}"}`
    : `  ${ids.get(node.id)}["${label(node.label)}"]`)
  const edges = graph.edges.map((edge) => {
    const condition = edge.label ? `|"${label(edge.label)}"|` : ''
    return `  ${ids.get(edge.from)} -->${condition} ${ids.get(edge.to)}`
  })
  return ['flowchart TD', ...nodes, ...edges].join('\n')
}
