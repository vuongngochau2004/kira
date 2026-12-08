/** What a turn did (tool steps) and the files a question was sent with, as saved or streamed. */
import { z } from 'zod'

const stepSchema = z.object({
  label: z.string().min(1),
  state: z.enum(['running', 'done', 'failed']),
  detail: z.string().optional().default(''),
})
export type TurnStep = z.infer<typeof stepSchema>

const attachmentSchema = z.object({ id: z.string().min(1), filename: z.string().min(1), file_type: z.string() })
export type Attachment = z.infer<typeof attachmentSchema>

function readList<T>(schema: z.ZodType<T>, value: unknown): T[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    const parsed = schema.safeParse(item)
    return parsed.success ? [parsed.data] : []
  })
}

export const readSteps = (value: unknown): TurnStep[] => readList(stepSchema, value)
export const readAttachments = (value: unknown): Attachment[] => readList(attachmentSchema, value)

/** Apply one `step` event: a new tool call, or the result of one already shown. */
export function upsertStep(steps: TurnStep[], event: unknown): TurnStep[] {
  const index = (event as { index?: unknown } | null)?.index
  const step = stepSchema.safeParse(event)
  if (typeof index !== 'number' || index < 0 || index > steps.length || !step.success) return steps
  const next = [...steps]
  next[index] = step.data
  return next
}
