'use client'

import type { ReactNode } from 'react'

type BadgeVariant = 'green' | 'yellow' | 'red' | 'muted' | 'blue' | 'purple' | 'orange'

interface BadgeProps {
  variant?: BadgeVariant
  className?: string
  children: ReactNode
}

/*
 * Status chips: state color on its own /10 tint, all >= 5.0:1 as text. The
 * variant names are kept for the existing call sites; they map onto the
 * semantic tokens (green = success, yellow/orange = warning, red = error,
 * blue = info). A hairline in the same hue keeps the chip legible without
 * relying on the tint alone.
 */
const styles: Record<BadgeVariant, string> = {
  green: 'bg-v2-success/10 text-v2-success border-v2-success/25',
  yellow: 'bg-v2-warning/10 text-v2-warning border-v2-warning/25',
  orange: 'bg-v2-warning/10 text-v2-warning border-v2-warning/25',
  red: 'bg-v2-error/10 text-v2-error border-v2-error/25',
  blue: 'bg-v2-info/10 text-v2-info border-v2-info/25',
  purple: 'bg-v2-purple/10 text-v2-purple border-v2-purple/25',
  muted: 'bg-v2-border/50 text-v2-text-secondary border-v2-border',
}

export default function Badge({ variant = 'muted', className = '', children }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${styles[variant]} ${className}`}
    >
      {children}
    </span>
  )
}
