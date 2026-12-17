# Unslop Refactor - conversation-center-ext

Project-specific architecture, guardrails, quality gates, and verification details for `dashboard-extensions/conversation-center-ext`.

## Repository & Paths

- **GitLab project**: `aircall/dashboard-extensions/conversation-center-ext`
- **Local checkout**: `~/Documents/gitlab/dashboard-extensions/conversation-center-ext` (or `~/Documents/gitlab/aircall/dashboard-extensions/conversation-center-ext` on MVM)
- **Worktree helper**: `scripts/new-worktree.sh <dir-name> [branch] [base-ref]`
- **Poteto mode**: Yes (`.agents/skills/poteto-mode/SKILL.md`)
- **MR watcher**: `gitlab-mr-watch-events` (webhook-enabled)
- **Merge method**: Fast-forward (`ff`)

## Architecture Layers (Enforced in `.dependency-cruiser.mjs`)

| Layer | Responsibility | Forbidden Runtime Dependencies |
| --- | --- | --- |
| `src/graphql/` | GraphQL documents & types only | `pages`, `components`, `hooks`, `contexts`, `states`, `store`, `utilities` |
| `src/store/` | Scoped Zustand slices & persistent stores | `pages`, `components`, `hooks`, `contexts`, `states`, `graphql` |
| `src/utilities/` | Pure snake_case helpers | React, hooks, Apollo, stores, contexts, states, components, pages |
| `src/states/` | Atomic URL search-param hooks & table types | `components`, `graphql`, `store`, `contexts`, `pages` |
| `src/contexts/` | Thin React context wiring only | `graphql`, Apollo, `components`, `pages` |
| `src/hooks/` | Shared data/domain hooks & Apollo services | `components`, `pages` |
| `src/components/` | Pure, prop-driven shared UI components | `pages`, `store`, `graphql`, `contexts`, `states` (except `*.decl.ts`), Apollo/Zustand/Router, data services |
| `src/pages/<feature>/` | Feature modules (`sections/`, `components/`, `hooks/`, `contexts/`, `store/`) | Cross-page imports; `components/` must be pure; `hooks/` must not import UI (`src/components/` or feature UI); `sections/` and `*.page.tsx` must not import `src/graphql/` directly |

## Quality Gates

Run before every commit and after any local rebase:

```bash
pnpm fix
pnpm check
pnpm ts:check
pnpm depcruise
pnpm fallow
```

## Adversary Browser Feature Check

- **Skill**: `.agents/skills/adversary-browser-feature-check/SKILL.md`
- **Staging target**: `https://dashboard.aircall-staging.com`
- **Dev server**: `PORTLESS_PORT=1355 portless <slug>.conversations-center-ext pnpm dev`
- **Primary routes to verify**:
  - `/conversations` (filters, search, table columns, preview drawer, upsell banner)
  - `/trackers` (list, create/edit form, detail view, aggregation tiles, preview drawer)
  - `/scorecards` (list, detail page, conversations tab, users evaluated tab, stats tab, form editor)
  - `/data-privacy`, `/contact-insights`, `/predicted-csat`, `/ai-assist-onboarding` (when settings hooks are touched)

## Conventions

- No barrel files (`index.ts` re-exports); always import modules by direct path.
- Never manually edit `CHANGELOG.md`.
- Commits: `refactor: description [CI-XXXX]` (or `chore:` for depcruise guardrails).
- E2E tests: stable `data-test` selectors only, never translated text.
