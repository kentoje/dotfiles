# Unslop Refactor - assets-page

Project-specific architecture, guardrails, quality gates, and verification details for `clients/assets-page`.

## Repository & Paths

- **GitLab project**: `aircall/clients/assets-page`
- **Local checkout**: `~/Documents/gitlab/assets-page` (or `~/Documents/gitlab/aircall/clients/assets-page` on MVM)
- **Worktree skill**: `.agents/skills/assets-page-worktree/SKILL.md`
- **Poteto mode**: Yes (`.agents/skills/poteto-mode/SKILL.md`)
- **MR watcher**: `gitlab-mr-watch-events` (webhook-enabled)
- **Merge method**: Fast-forward (`ff`)

## Architecture Layers

| Layer | Responsibility | Key SoC / SRP Rules |
| --- | --- | --- |
| `src/graphql/` | `gql.tada` queries, mutations, fragments from committed schema | Zero upward deps into UI, hooks, providers, or stores |
| `src/helpers/` | Pure domain mapping & formatting helpers | Pure functions only; no React, hooks, Apollo, stores, or components |
| `src/store/` | Zustand client stores | Zero runtime UI or GraphQL deps |
| `src/providers/` | React Context providers (for example `TranscriptScroll`) | Context wiring only; read `docs/decisions/002-transcript-scroll.md` before modifying scroll logic |
| `src/hooks/` | Data and business rule hooks (`useCall`, `use*Rule`, mutations) | No UI component imports; keep mutations separate from toast/tracking orchestration |
| `src/blocks/` | Reusable DS-style building blocks (`src/blocks/AGENTS.md`) | Strictly pure and prop-driven |
| `src/components/` | Feature components (one folder each, props in `*.decl.ts`) | Separate pure presentation from data/provider connectors |
| `src/routes/` | `AppRoutes.tsx` and the `Assets` shell | Thin routing & shell composition |

Check `.dependency-cruiser.mjs` first when starting a wave and tighten any unguarded shared-layer edges with exact file-level burn-down baselines.

## Quality Gates

```bash
pnpm fix
pnpm check
pnpm exec tsc -p tsconfig.build.json --noEmit
pnpm depcruise
pnpm fallow
pnpm test -- --run
```

## Adversary Browser Feature Check

- **Skill**: `.agents/skills/adversary-browser-feature-check/SKILL.md`
- **Staging target**: `https://assets.aircall-staging.com`
- **Dev server**: `PORTLESS_PORT=1355 portless <slug>.assets-page pnpm dev` (or `https://assets-dev.aircall-staging.com:3100` for presigned S3 CORS checks)
- **Primary routes to verify**:
  - `/calls/<callId>/<recording|voicemail>/summary`
  - `/calls/<callId>/<recording|voicemail>/info`
  - `/calls/<callId>/<recording|voicemail>/evaluation`
- **Important**: stay read-only on staging calls unless using the reserved mutation calls in `.agents/skills/verify-assets-page/SKILL.md`, and restore state immediately.

## Conventions

- Function declarations for components, `type` over `interface`, props in `*.decl.ts`, no React default imports, no barrel files.
- Commits and MR titles: `type(scope): description [CI-XXXX]` (checked by `scripts/ci/conventional-commit-check.sh`); branches `feat|fix|impr/CI-XXXX/description`.
- Never manually edit `CHANGELOG.md`.
- Map any new `data-test` in `.agents/skills/verify-assets-page/features/` and run `node --import tsx .agents/skills/verify-assets-page/scripts/check-feature-map.ts`.
