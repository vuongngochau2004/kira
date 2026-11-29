import { z } from 'zod'
import { savedDiagramSchema, type SavedDiagram } from '@/features/chat/diagram'

export const preparedActionSchema = z.object({
  operation_id: z.uuid(),
  expires_at: z.iso.datetime({ offset: true }),
  arguments: z.record(z.string(), z.json()),
  state: z.enum(['pending', 'confirmed', 'cancelled', 'expired', 'uncertain']),
})
export type PreparedAction = z.infer<typeof preparedActionSchema>

const partSchema = z.object({
  plugin: z.string().min(1),
  status: z.enum(['success', 'missing', 'clarification', 'unavailable']),
  text: z.string().min(1),
  format: z.enum(['text', 'markdown']).optional(),
  attribution: z.string().nullish(),
  action: preparedActionSchema.nullish(),
  diagram: z.unknown().optional(),
})
const partsSchema = z.array(partSchema).nonempty()
export type AnswerPart = Omit<z.infer<typeof partSchema>, 'diagram'> & {
  diagram?: SavedDiagram
  previewUnavailable?: boolean
}

/** Older or incompatible metadata leaves the canonical answer and its citations available. */
export function readAnswerParts(version: unknown, raw: unknown, content: string): AnswerPart[] | undefined {
  if (version !== 1 && version !== 2) return undefined
  const result = partsSchema.safeParse(raw)
  if (version === 2 && result.success && !result.data.some((part) => part.diagram != null)) return undefined
  if (result.success && result.data.map((part) => part.text).join('\n\n') === content) {
    return result.data.map(({ diagram, ...part }) => {
      if (version !== 2 || diagram == null) return part
      const parsed = savedDiagramSchema.safeParse(diagram)
      return parsed.success && part.status === 'success'
        ? { ...part, diagram: parsed.data }
        : { ...part, format: 'text', previewUnavailable: true }
    })
  }
  return undefined
}
