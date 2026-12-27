import { Anton, Space_Grotesk, Space_Mono } from 'next/font/google';

/**
 * Marketing-surface faces (design-system.ts → `marketingTypography`).
 *
 * Declared here — and applied only by `(marketing)/layout.tsx` — so the app
 * shell (dashboard, auth) no longer downloads Anton / Space Grotesk / Space Mono.
 * They are used solely by the `.display` / `.label-mono` utilities and the
 * `.mk-surface` body stack. Loading them on every route cost low-bandwidth
 * learners three extra font files for pages that never render them.
 */
export const anton = Anton({
  subsets: ['latin'],
  weight: '400',
  variable: '--font-anton',
  display: 'swap',
});

export const spaceGrotesk = Space_Grotesk({
  subsets: ['latin'],
  variable: '--font-grotesk',
  display: 'swap',
});

export const spaceMono = Space_Mono({
  subsets: ['latin'],
  weight: ['400', '700'],
  variable: '--font-spacemono',
  display: 'swap',
});
