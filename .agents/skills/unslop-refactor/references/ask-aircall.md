# Unslop Refactor - ask-aircall

Project-specific architecture, guardrails, quality gates, and verification details for `clients/ask-aircall`.

## Repository & Paths

- **GitLab project**: `aircall/clients/ask-aircall`
- **Local checkout**: `~/Documents/gitlab/ask-aircall` (or `~/Documents/gitlab/aircall/clients/ask-aircall` on MVM)
- **Poteto mode**: Yes (`.agents/skills/poteto-mode/SKILL.md`)
- **MR watcher**: `gitlab-mr-watch-events` (webhook-enabled)
- **Toolchain**: Vite+ (`vp`) for dev, build, Vitest (`vp test`), Oxlint (`typeAware` + `oxlint-plugin-react-doctor`), Oxfmt (`sortTailwindcss`).

## Architecture Layers (Enforced by Oxlint + `.dependency-cruiser.mjs`)

| Layer | Responsibility | Key SoC / SRP Rules |
| --- | --- | --- |
| `packages/contract/` | Published `@aircall/ask-aircall-contract` types, tracking constants, runtime validator | Zero app imports |
| `src/conductor/` | Conductor HTTP client, AI SDK transport, Context-scoped Zustand `Chat` & `Sessions` stores | Protocol/transport/store only; organized into `hooks/`, `helpers/`, `stores/`, `context/`, `types/` |
| `src/state/` | Hoisted `AskAircallProvider` context and session orchestration | Provider wiring only (`hooks/`, `helpers/`, `context/`) |
| `src/shared/` | Cross-module building blocks (`components/`, `hooks/`, `helpers/`, `context/`, `const/`, `motion/`, `suggestions/`, `tracking/`) | Reusable across feature components; `motion/react` isolated inside `src/shared/motion/` |
| `src/components/<feature>/` | Scoped kebab-case feature modules (`ask-aircall-*`) | Must consume focused `AskAircallContext` slice hooks (`useAskAircallAdapter`, `useAskAircallActions`, `useAskAircallSessions`, `useAskAircallSessionState`, `useAskAircallMessages`), never monolithic `useAskAircall()` |
| `src/styles/` | Host-safe `ask:` prefixed Tailwind v4 (`chat.css`, no preflight) + modular CSS partials | Keep `chat.css` thin; colocate `prefers-reduced-motion` rules |

Consult `docs/architecture.md` and `docs/decisions/` before refactoring state, contexts, props, hooks, or CSS.

## Quality Gates

```bash
pnpm fix
pnpm check
pnpm typecheck
pnpm depcruise
pnpm fallow
pnpm test
```

## Adversary Browser Feature Check

- **Skill**: `.agents/skills/adversary-browser-feature-check/SKILL.md`
- **Staging target**: `https://ask.aircall-staging.com` (standalone) and `https://dashboard.aircall-staging.com` (federated host launcher)
- **Local dev**: `pnpm run dev:mock` (deterministic MSW sandbox with `?surface=`, `?layout=`, `?theme=`, `?locale=`, `?pageContext=`, `?session=`) or `pnpm run dev:portless` (per-worktree HTTPS `.localhost` URL)
- **Key surfaces to verify**:
  - Home input (`?layout=home`), full-page (`?layout=full-page`), side-panel (`?layout=side-panel`), and `both` across `light` and `dark` themes
  - Session creation, streaming turn stop/resume, virtualized sidebar listing, session rename/delete dialogs, and `?session=` deep-link reload
  - Isolated component playground (`/playground?component=<Name>`)

## Conventions

- All files under `src/` use `kebab-case`, keep the `ask-aircall-` prefix on component folders/files, and avoid barrel files.
- Never depend on `react-router` or `@tanstack/react-router` inside the MFE core.
- Share only `react` and `react-dom` as Module Federation singletons.
- Commits and MR titles: `type(scope): description [CI-XXXX]` (checked by `scripts/ci/conventional-commit-check.sh`); branches `feat|fix|impr/CI-XXXX/description`.
- Never manually edit `CHANGELOG.md`.
