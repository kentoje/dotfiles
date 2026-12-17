# Unslop Refactor - Common Ground

Shared rules, scoring rubric, static audit methodology, and swarm orchestration protocol across all Aircall frontend repositories.

## Core Principles

1. **Separation of Concerns (SoC)**
   - Data fetching (GraphQL/HTTP/Apollo/React Query), client stores (Zustand), URL state, React contexts, pure utilities, and UI presentation belong in distinct layers with one-way dependencies.
   - Shared UI components (`src/components/`, `src/blocks/`, `src/shared/components/`) must be prop-driven and reusable, never directly importing stores, GraphQL documents, routers, or page internals.
   - Pure utilities (`src/utilities/`, `src/helpers/`) must never import React, hooks, stores, or network clients.
   - Type-only imports (`import type`) across layers are acceptable; runtime imports across forbidden boundaries are errors.

2. **Single Responsibility Principle (SRP)**
   - Target <= 200 LOC for components, hooks, and sections; treat > 300 LOC non-constant/non-fixture files as refactor candidates.
   - Split god-hooks that fuse GraphQL mutations, toast notifications, Segment telemetry, and router navigation into pure mutation hooks composed with thin orchestration hooks.
   - Keep `.page.tsx` files as thin layout shells and `sections/` as thin connectors between hooks and pure components.

## Scoring Rubric (0 to 10)

Score each codebase area on **SoC** (50%) and **SRP** (50%), then compute the LOC-weighted overall score:

- **9.0 - 10.0**: Zero runtime boundary leaks, enforced by `dependency-cruiser` at `error`, 0 files > 200L (excluding constants/fixtures).
- **8.0 - 8.9**: Zero or near-zero runtime leaks, well-decomposed modules, only minor SRP/length hotspots remaining.
- **7.0 - 7.9**: Clean feature boundaries, moderate multi-layer mixing or mutation+toast+telemetry coupling in hooks.
- **6.0 - 6.9**: Noticeable layer leaks or several 250-350L multi-layer orchestrators.
- **< 6.0**: Shared UI coupled to stores/GraphQL, inverted dependencies (`hooks -> components`), or 400L+ monoliths.

## Static Audit Checklist

Before and after every wave, run a Node script over `src/` (excluding `*.test.*`, `*.spec.*`, `*.stories.*`, `__mocks__`, `__tests__`, and generated `graphql-env.d.ts`) to measure:

- File count, LOC, files > 200L, and files > 300L per area.
- Runtime-only cross-layer imports (ignoring `import type`):
  - `components -> graphql | store | contexts | states | router | pages`
  - `utilities/helpers -> react | hooks | graphql | store | components | pages`
  - `hooks -> components | pages`
  - `states -> components | graphql | store | contexts | pages`
  - `contexts/providers -> graphql | components | pages`
  - `pages/A -> pages/B` (cross-feature coupling)
- Top 20 largest non-constant files and top 15 most layer-mixed files.
- Hooks combining GraphQL queries/mutations with >= 2 UI side effects (`toast`, `track`, `navigate`).

## Dependency-Cruiser Burn-Down Pattern

Always enforce new rules in **MR #1** before launching the swarm:

1. Use `severity: "error"` with `to: { dependencyTypesNot: ["type-only"], ... }`.
2. Exempt existing offenders with **exact file-level regexes** in `from.pathNot`, never whole directories, tagged with `// [<TICKET> Lane N] Burn-down baseline`.
3. Verify with a negative test (temporarily remove one baseline entry and confirm `pnpm depcruise` fails with an error).
4. Merge MR #1 to `main` so every swarm MVM clones the active guardrails.
5. Each swarm lane must delete its own `[<TICKET> Lane N]` baseline lines in the same MR that fixes those files.

## Remote Lambda MicroVM Swarm Template

Use one machine per lane (`mvm new <slug> --ttl 8h --json`) and dispatch Pi + Gemini 4 Neon (`mvm agent <name> --agent pi --prompt-file /tmp/prompt-<name>.md`).

Every lane prompt must include:

- `/skill:Poteto Mode` (when the repo includes `.agents/skills/poteto-mode/SKILL.md`).
- `aircall-dev-flow` through phase 6, opening the MR as **ready** (never draft).
- Exact repo path, fresh branch off `origin/main`, existing Jira ticket key (do not create another), and `expiresAt` from `mvm ls --json`.
- Exact scope, exact `.dependency-cruiser.mjs` baseline entries to burn down, and explicit non-goals.
- Requirement to run the repo's `adversary-browser-feature-check` against staging on affected routes.
- Requirement to run `gitlab-mr-watch-events` (or `gitlab-mr-watch-and-fix` if webhooks are not configured) until CI is green, Qodo has reviewed the head SHA, and **zero dangling Bugbot comments** or unresolved threads remain.
- Instruction to document durable architecture patterns under `docs/` + a brief `AGENTS.md` entry only when relevant.
- Instruction: **Do not merge or deploy** (the laptop orchestrator runs the merge train).

## Fast-Forward Merge Train Protocol

1. Never merge an MR with unresolved discussions, dangling Bugbot/Qodo comments, or a red pipeline.
2. Merge one MR at a time (smallest/least-conflicting first, or foundational layers before shared UI):
   - Try server-side rebase (`PUT /merge_requests/:iid/rebase`) first.
   - If server-side rebase fails due to conflicts (common on `.dependency-cruiser.mjs` or `AGENTS.md`), rebase locally in a clean worktree, run full local quality gates (`depcruise`, `fix`, `check`, `typecheck`), and push with `--force-with-lease`.
   - Arm `merge_when_pipeline_succeeds=true` and `should_remove_source_branch=true`.
3. Immediately run `mvm rm <name> --discard` once a lane's MR is merged.
4. Never remove MVM machines created by other sessions (`mvm ls` first).

## Weekly Periodic Cadence

1. Monday / scheduled run: execute the static audit script on `main` and check if any new files crossed > 250L, > 4 layers, or introduced new side-effect-heavy hooks.
2. If score < 9.0 or new hotspots appeared, open a single guardrail MR (if new depcruise rules apply), spawn 2 to 4 targeted MVM lanes, merge green MRs, and publish the updated Before/After `/show-me html`.
3. Keep each weekly wave bounded to <= 5 lanes so rebase churn stays minimal.
