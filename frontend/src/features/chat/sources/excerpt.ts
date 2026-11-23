const TABLE_SEPARATOR = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/

/** Excerpt text for reading: markdown table rows become "a · b", separator rows are dropped. */
export function readableExcerpt(text: string): string {
  return text
    .trim()
    .split('\n')
    .filter((line) => !TABLE_SEPARATOR.test(line))
    .map((line) => {
      const trimmed = line.trim()
      if (!trimmed.startsWith('|')) return line
      return trimmed
        .replace(/^\|/, '')
        .replace(/\|$/, '')
        .split('|')
        .map((cell) => cell.trim())
        .join(' · ')
    })
    .join('\n')
}
