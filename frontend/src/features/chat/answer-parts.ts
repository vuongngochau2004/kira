import { z } from 'zod'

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
  attribution: z.string().nullish(),
  action: preparedActionSchema.nullish(),
})
const partsSchema = z.array(partSchema).nonempty()
export type AnswerPart = z.infer<typeof partSchema>

/** Older or incompatible metadata leaves the canonical answer and its citations available. */
export function readAnswerParts(version: unknown, raw: unknown, content: string): AnswerPart[] | undefined {
  if (version !== 1) return undefined
  const result = partsSchema.safeParse(raw)
  if (result.success && result.data.map((part) => part.text).join('\n\n') === content) {
    return result.data
  }
  return undefined
}
