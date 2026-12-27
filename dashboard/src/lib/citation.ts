/**
 * Parse a textbook source string into structured parts.
 *
 * Two shapes reach the UI:
 *   - API metadata (`tutor_agent.py`): `"Grade 9, Unit 2: Cell Structure, Mitosis, p.41"`
 *     (comma-joined, any part may be missing)
 *   - the tutor's inline citation: `"(Grade 10, Unit 3: Biochemical Molecules, p. 77)"`
 *
 * The parser is deliberately forgiving: anything it cannot classify is kept in
 * `detail`, and when nothing is recognised the caller falls back to `raw`, so a
 * malformed source is still shown verbatim rather than dropped.
 */
export interface ParsedCitation {
  grade?: string
  unit?: string
  page?: string
  /** Unit title and/or topic, joined for display. */
  detail?: string
  raw: string
}

export function parseCitation(raw: string): ParsedCitation {
  const text = raw.trim().replace(/^\(\s*/, '').replace(/\s*\)$/, '')
  const out: ParsedCitation = { raw }
  const detail: string[] = []

  for (const part of text.split(',').map((p) => p.trim()).filter(Boolean)) {
    const grade = /^Grade\s*(\d{1,2})$/i.exec(part)
    const page = /^pp?\.?\s*(\d{1,4})$/i.exec(part)
    const unit = /^Unit\s*(\d{1,2})\s*(?:[:\-–]\s*(.+))?$/i.exec(part)
    if (grade && !out.grade) out.grade = grade[1]
    else if (page && !out.page) out.page = page[1]
    else if (unit && !out.unit) {
      out.unit = unit[1]
      if (unit[2]) detail.push(unit[2].trim())
    } else detail.push(part)
  }

  if (detail.length) out.detail = detail.join(' · ')
  return out
}

/** True when the parser recognised at least one structured field. */
export function isStructured(c: ParsedCitation): boolean {
  return Boolean(c.grade || c.unit || c.page)
}
