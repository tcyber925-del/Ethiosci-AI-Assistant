# Dashboard (Next.js) — Agent Instructions

Applies to everything under `dashboard/`. Root `AGENTS.md` still applies.

## Read before editing

| File | Read when |
|------|-----------|
| `CONTEXT.md` | Any dashboard work — vocabulary (DashboardV2, InsightCard, Marketing surface, …) and terms to avoid |
| `DESIGN.md` | Editing the `(marketing)` route group or `src/components/landing/` — normative for marketing only |
| `DESIGN-dashboard.md` | Editing the `(dashboard)` app shell or `src/components/dashboard-v2/` — normative for the app shell only |
| `../.impeccable/surfaces/dashboard-src-app-marketing-page-tsx.md` | Editing `src/app/(marketing)/page.tsx`, `src/components/landing/`, or `src/styles/design-system.ts` — surface brief; don't drift from the generated design |
| `docs/error-handling.md` | Touching any `catch`, `setError`, or `_fetch*` call site |
| `../.opencode/rules/modules.md` | Gamification widgets (`src/components/gamification/`) |

Never apply one design file's tokens to the other surface.

## Checks

```bash
npx tsc --noEmit
npm run lint
npm test              # vitest
npm run i18n:check    # en.json / am.json key parity
```

User-facing strings go in both `messages/en.json` and `messages/am.json`.
