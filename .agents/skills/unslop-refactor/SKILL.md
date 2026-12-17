---
name: unslop-refactor
description: Periodic Separation of Concerns (SoC) and Single Responsibility Principle (SRP) codebase audit and parallel remote Lambda MicroVM refactoring swarm. Audits any supported Aircall frontend repo (conversation-center-ext, assets-page, ask-aircall), tightens .dependency-cruiser.mjs with explicit burn-down baselines first, spawns one remote Lambda MicroVM (Pi + Gemini 4 Neon) per improvement lane with adversary-browser-feature-check and gitlab-mr-watch-events, merges green MRs along a fast-forward train, and outputs a before/after /show-me html report. Use for weekly or periodic architecture cleanup, "unslop refactor", "tighten architecture and launch swarm", or raising SoC/SRP scores across a repo.
---

# Unslop Refactor (Periodic SoC & SRP Swarm)

Run a structured, repeatable architecture cleanup cycle focused strictly on **Separation of Concerns (SoC)** and **Single Responsibility Principle (SRP)**.
Designed to run periodically (for example weekly) by combining static analysis, mechanical `dependency-cruiser` guardrails, and a parallel swarm of remote Lambda MicroVM agents.

## When to use

- Periodic (weekly/bi-weekly) codebase hygiene to prevent architectural drift and file bloat.
- Tightening `.dependency-cruiser.mjs` across shared layers and burning down existing violations to zero.
- Auditing a repo's SoC/SRP health before and after a multi-lane refactor with `/show-me html`.

## Required references

Always load **both**:

1. `references/common-ground.md` - scoring rubric, static audit script, depcruise baseline burn-down pattern, MVM swarm dispatch template, merge-train rules, and weekly cadence checklist.
2. The target project's guide:
   - `references/conversation-center-ext.md`
   - `references/assets-page.md`
   - `references/ask-aircall.md`

## Core workflow (6 phases)

1. **Baseline static audit (`/show-me html`)**
   - Run the static SoC/SRP audit script from `references/common-ground.md` against `main`.
   - Score every codebase area (0 to 10) on SoC and SRP, list runtime boundary leaks, files >200L/>300L, and multi-layer hotspots.
   - Save the baseline metrics and open the initial `/show-me html` scorecard.

2. **Guardrail MR first (`.dependency-cruiser.mjs`)**
   - Create or reuse a Jira `Task` (`jira-issue-create` skill) for commit/MR titles.
   - Add missing architectural boundary rules at `severity: "error"` with `dependencyTypesNot: ["type-only"]`.
   - Pin exact **file-level** `pathNot` burn-down baselines labeled by lane (never exempt whole directories, so new files are caught immediately).
   - Verify with a negative test that removing one baseline entry triggers an error.
   - Open a ready MR, watch with `gitlab-mr-watch-events`, ensure Qodo & Bugbot have zero dangling comments, and **merge to `main` before spawning the swarm**.

3. **Partition into disjoint lanes**
   - Group remaining baseline burn-downs and SRP monoliths into 3 to 6 **non-overlapping lanes** so parallel MRs minimize merge conflicts.
   - Typical split: foundational layers (`hooks/` + `utilities/`), state/context layers (`states/` + `contexts/`), shared UI (`components/`), feature pages (one lane per large page), and bootstrap/sandbox/mocks.

4. **Spawn parallel `remote-lambda-microvm-machine` swarm**
   - Start one MVM per lane in parallel: `mvm new <slug> --ttl 8h --json`.
   - Dispatch **Pi with Gemini 4 Neon** (`mvm agent <name> --agent pi --prompt-file <file>`).
   - Every lane prompt must require:
     - Repo's `poteto-mode` (where available).
     - `aircall-dev-flow` through phase 6, opening a **ready** MR.
     - Exact `[TICKET Lane X]` `.dependency-cruiser.mjs` baseline entries to burn down to zero.
     - Repo's `adversary-browser-feature-check` comparing local portless dev server against staging (zero regressions).
     - `gitlab-mr-watch-events` until pipeline green, Qodo reviewed, and **zero dangling Bugbot comments**.
     - Optional pattern documentation under `docs/` + a concise `AGENTS.md` entry only when introducing a durable convention.
     - Explicit `expiresAt` and explicit non-goals (files owned by other lanes).
     - Do not merge or deploy from inside the remote agent.
   - Verify every machine via `tuios capture-pane -s main` within 60 seconds.

5. **Fast-forward merge train**
   - As each lane MR turns green with Qodo reviewed and zero unresolved threads or dangling Bugbot comments:
     - Rebase cleanly onto `origin/main` (server-side rebase first; local worktree conflict resolution if needed, followed by full local quality gates).
     - Arm `merge_when_pipeline_succeeds=true` with `should_remove_source_branch=true`.
     - Terminate each finished MVM (`mvm rm <name> --discard`) immediately after its MR merges so it stops accruing cost.

6. **Post-merge verification & Before/After `/show-me html`**
   - Pull `main`, verify `0` remaining burn-down baselines in `.dependency-cruiser.mjs`, and verify `pnpm depcruise` passes with 0 violations.
   - Re-run the exact same static SoC/SRP audit script.
   - Generate and open a Before vs. After `/show-me html` comparing scores, runtime boundary leaks, monolith LOC reductions, and merged MR links.
