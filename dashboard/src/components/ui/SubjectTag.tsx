'use client'

import { useTranslations } from 'next-intl'
import { subjectClasses, toSubjectKey } from './subjects'

interface SubjectTagProps {
  /** `biology` | `chemistry` | `physics` | `mathematics` (case-insensitive). */
  subject: string
  className?: string
}

/** A small subject-colored chip: dot + translated subject name. */
export function SubjectTag({ subject, className = '' }: SubjectTagProps) {
  const t = useTranslations('subjectgrade')
  const key = toSubjectKey(subject)
  const s = subjectClasses(subject)

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${s.tint} ${s.text} ${s.border} ${className}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${s.spine}`} />
      {key ? t(`subject_${key}`) : subject}
    </span>
  )
}

export default SubjectTag
