/** Legal-corpus citations: which article they cite and how valid their document is. */

export interface LegalCitation {
  /** Số hiệu, e.g. 45/2019/QH14 */
  documentNumber: string
  /** Article or clause key from the backend, e.g. D35 or D35.K2 */
  provision: string
  /** Validity as vbpl.vn names it, e.g. Còn hiệu lực */
  status: string
  /** The document page on vbpl.vn; empty for an uploaded file */
  url: string
}

const PROVISION = /^D(\d+[a-zđ]?)(?:\.K(\d+[a-zđ]?)(?:\.([a-zđ]))?)?$/

/** `D35.K2.a` reads as `Điều 35 khoản 2 điểm a`. */
export function provisionLabel(key: string): string {
  const match = PROVISION.exec(key)
  if (!match) return ''
  const [, article, clause, point] = match
  return [`Điều ${article}`, clause && `khoản ${clause}`, point && `điểm ${point}`].filter(Boolean).join(' ')
}

/** The legal part of a backend citation, or undefined for a chat attachment. */
export function legalCitation(raw: Record<string, unknown>): LegalCitation | undefined {
  const documentNumber = typeof raw.document_number === 'string' ? raw.document_number : ''
  if (!documentNumber) return undefined
  const text = (key: string) => (typeof raw[key] === 'string' ? (raw[key] as string) : '')
  return { documentNumber, provision: text('provision'), status: text('status_name'), url: text('source_url') }
}

/** The fixed reminder under answers that cite the legal corpus (QĐ 35/2026/QĐ-TTg Điều 5 khoản 4). */
export const LEGAL_DISCLAIMER = 'Thông tin chỉ mang tính tham khảo, không thay thế ý kiến của cơ quan có thẩm quyền.'
