/**
 * Subject identity for the four science subjects.
 *
 * Each subject owns one text-safe color (>= 5.0:1 on paper and on its own /10
 * tint; see globals.css). Class names are written out in full so Tailwind can
 * see them — do not build them with template strings.
 */
export type SubjectKey = 'biology' | 'chemistry' | 'physics' | 'mathematics'

export interface SubjectClasses {
  /** Text / icon color. */
  text: string
  /** 10% wash for chips and tiles. */
  tint: string
  /** Solid fill for spines, dots and rules. */
  spine: string
  /** Hairline in the subject color. */
  border: string
}

export const SUBJECT_CLASSES: Record<SubjectKey, SubjectClasses> = {
  biology: { text: 'text-v2-bio', tint: 'bg-v2-bio/10', spine: 'bg-v2-bio', border: 'border-v2-bio/30' },
  chemistry: { text: 'text-v2-chem', tint: 'bg-v2-chem/10', spine: 'bg-v2-chem', border: 'border-v2-chem/30' },
  physics: { text: 'text-v2-phys', tint: 'bg-v2-phys/10', spine: 'bg-v2-phys', border: 'border-v2-phys/30' },
  mathematics: { text: 'text-v2-math', tint: 'bg-v2-math/10', spine: 'bg-v2-math', border: 'border-v2-math/30' },
}

/** Fallback when the subject is unknown: the neutral accent. */
export const NEUTRAL_SUBJECT: SubjectClasses = {
  text: 'text-v2-accent',
  tint: 'bg-v2-accent/10',
  spine: 'bg-v2-accent',
  border: 'border-v2-accent/30',
}

export function toSubjectKey(value?: string | null): SubjectKey | null {
  const v = value?.trim().toLowerCase()
  return v && v in SUBJECT_CLASSES ? (v as SubjectKey) : null
}

export function subjectClasses(value?: string | null): SubjectClasses {
  const key = toSubjectKey(value)
  return key ? SUBJECT_CLASSES[key] : NEUTRAL_SUBJECT
}
