import type { Config } from 'tailwindcss';
import { marketing, marketingTypography, radii } from './src/styles/design-system';

/**
 * Tailwind config.
 *
 * Converted from `tailwind.config.js` so the theme can import
 * `src/styles/design-system.ts`. Dashboard tokens (`v2-*`) are the
 * "Annotated Textbook" palette defined in `src/app/globals.css`; the legacy
 * names (`primary`, `accent-gold/teal`, `foreground`…) are ALIASES of those
 * tokens so older routes follow the palette without per-file edits. The
 * `ink`/`mint`/... block below is the separate `(marketing)` world.
 */
const alpha = (v: string) => `color-mix(in srgb, var(${v}) calc(100% * <alpha-value>), transparent)`;

const config: Config = {
  content: ['./src/**/*.{js,ts,jsx,tsx,mdx}'],
  theme: {
    extend: {
      colors: {
        background: 'var(--v2-bg)',
        'background-secondary': 'var(--v2-surface)',
        foreground: 'var(--v2-text-primary)',
        'foreground-muted': 'var(--v2-text-secondary)',
        border: 'var(--v2-border)',
        'border-light': 'var(--v2-border-strong)',
        card: 'var(--v2-surface)',
        'card-hover': 'color-mix(in srgb, var(--v2-surface) 97%, var(--v2-text-primary) 3%)',
        /* Legacy emerald `primary` retired: now an alias of the accent token, so
           `bg-primary`, `text-primary`, `ring-primary/…` etc. resolve to manuscript red. */
        primary: {
          DEFAULT: alpha('--v2-accent'),
          hover: alpha('--v2-accent-hover'),
        },
        /* Legacy gamification names, mapped onto semantic tokens. */
        accent: {
          gold: alpha('--v2-warning'),   /* ochre seal */
          teal: alpha('--v2-success'),   /* teff green */
        },
        /* DashboardV2 design tokens — alpha-compatible via color-mix */
        'v2-bg': 'color-mix(in srgb, var(--v2-bg) calc(100% * <alpha-value>), transparent)',
        'v2-surface': 'color-mix(in srgb, var(--v2-surface) calc(100% * <alpha-value>), transparent)',
        'v2-text-primary': 'color-mix(in srgb, var(--v2-text-primary) calc(100% * <alpha-value>), transparent)',
        'v2-text-secondary': 'color-mix(in srgb, var(--v2-text-secondary) calc(100% * <alpha-value>), transparent)',
        'v2-text-muted': alpha('--v2-text-muted'),
        'v2-border': 'var(--v2-border)',
        'v2-border-strong': 'var(--v2-border-strong)',
        'v2-focus': 'var(--v2-focus)',
        'v2-accent': 'color-mix(in srgb, var(--v2-accent) calc(100% * <alpha-value>), transparent)',
        'v2-accent-hover': 'color-mix(in srgb, var(--v2-accent-hover) calc(100% * <alpha-value>), transparent)',
        'v2-accent-muted': 'var(--v2-accent-muted)',
        'v2-on-accent': alpha('--v2-on-accent'),
        'v2-info': alpha('--v2-info'),
        'v2-purple': alpha('--v2-purple'),
        /* Subjects (biology / chemistry / physics / mathematics) */
        'v2-bio': alpha('--v2-bio'),
        'v2-chem': alpha('--v2-chem'),
        'v2-phys': alpha('--v2-phys'),
        'v2-math': alpha('--v2-math'),
        'v2-success': 'color-mix(in srgb, var(--v2-success) calc(100% * <alpha-value>), transparent)',
        'v2-warning': 'color-mix(in srgb, var(--v2-warning) calc(100% * <alpha-value>), transparent)',
        'v2-error': 'color-mix(in srgb, var(--v2-error) calc(100% * <alpha-value>), transparent)',
        'v2-purple-rule': 'color-mix(in srgb, var(--v2-purple-rule) calc(100% * <alpha-value>), transparent)',
        'v2-link-hover': 'color-mix(in srgb, var(--v2-link-hover) calc(100% * <alpha-value>), transparent)',
        /* Marketing surface (design-system.ts → `marketing`) */
        ink: marketing.ink,
        slate: marketing.slate,
        mint: marketing.mint,
        violet: marketing.violet,
        meta: marketing.meta,
        soft: marketing.soft,
        line: marketing.line,
        sun: marketing.sun,
        pink: marketing.pink,
        flame: marketing.flame,
        volt: marketing.volt,
      },
      borderRadius: {
        /* design-system.ts radii — marketing scale (2/4/20/24/30/40) */
        input: radii.input,
        micro: radii.micro,
        card: radii.card,
        feature: radii.feature,
        stage: radii.stage,
        cta: radii.cta,
      },
      fontFamily: {
        sans: [
          'var(--font-inter)',
          'system-ui',
          'var(--font-ethiopic)',
          'Noto Sans Ethiopic',
          'sans-serif',
        ],
        /* Reading + display serif (Source Serif 4) with the Ethiopic serif for fidel. */
        display: [
          'var(--font-serif)',
          'Georgia',
          'var(--font-ethiopic-serif)',
          'Noto Serif Ethiopic',
          'serif',
        ],
        serif: [
          'var(--font-serif)',
          'Georgia',
          'var(--font-ethiopic-serif)',
          'Noto Serif Ethiopic',
          'serif',
        ],
        mono: [
          'var(--font-jbmono)',
          'var(--font-ethiopic)',
          'Noto Sans Ethiopic',
          'monospace',
        ],
        /* Marketing surface stacks (design-system.ts → `marketingTypography`) */
        grotesk: [
          marketingTypography.body,
        ],
        ethiopic: ['var(--font-ethiopic)', 'Noto Sans Ethiopic', 'sans-serif'],
      },
    },
  },
  plugins: [],
};

export default config;
