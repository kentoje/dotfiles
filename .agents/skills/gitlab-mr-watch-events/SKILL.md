---
name: gitlab-mr-watch-events
description: Event-driven GitLab MR watcher backed by a dedicated AWS webhook receiver (API Gateway, Lambda, SNS, per-MR SQS) that shares the readiness checker and fix rules with gitlab-mr-watch-and-fix. Use when watching an MR on webhook-enabled repos to wake immediately on MR, pipeline, and comment events with automatic fallback to polling.
---

# GitLab MR watch (event-driven)

Watch one existing GitLab MR using webhook events delivered through a dedicated AWS receiver and per-MR SQS queue.
Readiness verdicts and all fix, draft-preservation, review-request, and thread-handling rules are shared with `gitlab-mr-watch-and-fix`.
Use `gitlab-mr-watch-and-fix` directly as the standalone polling fallback on repos without webhooks or when the queue is unavailable.

## Configuration (environment variables)

Configure these in your local private shell environment (never commit real account IDs, ARNs, or endpoints):

- `GITLAB_MR_WATCH_SNS_TOPIC_ARN`: SNS topic ARN from the Terraform stack output (`sns_topic_arn`).
- `GITLAB_MR_WATCH_AWS_PROFILE`: AWS CLI profile with access to the SNS topic and per-MR SQS queues.
- `GITLAB_MR_WATCH_AWS_REGION`: AWS region (defaults to `us-west-2`).

Infrastructure is managed by the Terraform stack in `~/.agents/skills/gitlab-mr-watch-events/infra/` (configured via gitignored `terraform.tfvars` or `TF_VAR_*`).
Run `terraform -chdir=~/.agents/skills/gitlab-mr-watch-events/infra output` to inspect the deployed webhook URL, SNS topic ARN, audit queue URL, and Secrets Manager secret name.

Each watched MR gets its own SQS queue (`gitlab-mr-watch-<project-slug>-mr-<iid>`) subscribed to the SNS topic with a `routing_key` filter policy matching only that MR (and its source branch for non-MR branch pipelines).
A watcher cannot consume events belonging to another MR.

## Safety and shared rules

Follow every safety rule, action rule, budget, and final-report requirement from `~/.agents/skills/gitlab-mr-watch-and-fix/SKILL.md`:

- Preserve drafts; never mark an MR ready unless the user explicitly asks.
- Never merge or deploy unless the user explicitly asks; rebasing the MR's own source branch onto `origin/<target_branch>` and pushing with `--force-with-lease` is allowed to resolve merge conflicts (`rebase_branch`).
- Verify the current `head_sha` before acting on CI failures, bot review requests, or threads.
- Keep the loop running in the foreground inside your turn; never end a turn claiming monitoring is still running.
- Only one watcher (event-driven or polling) can hold the per-MR lock (`~/.cache/gitlab-mr-watch/locks/`) at a time.

## Running the event-driven watcher

```bash
P=org/group/project
IID=72
python3 ~/.agents/skills/gitlab-mr-watch-events/scripts/mr_watch_events.py \
  --project "$P" --iid "$IID" --max-wait-seconds 480
```

- Give the shell call a timeout above 480 seconds (e.g. `timeout: 600` in pi).
- At startup, the script runs `~/.agents/skills/gitlab-mr-watch-and-fix/scripts/mr_readiness_check.py` once without `--wait`.
- If the verdict is `pending`, it subscribes the per-MR SQS queue and waits for webhook events or the next timed recheck.
- On every wake-up, it drains duplicate/burst events by `event_uuid` and re-runs `mr_readiness_check.py` without `--wait` against the live GitLab head SHA.
- Exit codes and JSON verdict schema match `mr_readiness_check.py` (`0` ready / `merged` / `closed`, `10` action_required, `20` pending, `30` draft_preserved, `2` error), with an added `watcher` object summarizing mode, events received, timed rechecks, and fallback state.
- Bugbot commit-status gating is opt-in (`--require-bugbot`); by default, the watcher waits on CI + Qodo and still enforces any posted Bugbot threads without stalling for 15 minutes or posting `bugbot run` when Bugbot does not run.
- On `Merge Request Hook:merge` (or `close`), the watcher wakes immediately, sees `verdict: "merged"` (or `"closed"`), and exits `0`.

## Webhook signals and timed rechecks

GitLab project webhooks emit:

- `Merge Request Hook`: pushes/updates, draft/ready toggles, approvals, merge/close.
- `Pipeline Hook`: pipeline state transitions (`created`, `running`, `success`, `failed`, `canceled`).
- `Note Hook`: newly created MR comments and discussion notes.

Known webhook gaps handled by timed rechecks (`--bot-recheck-seconds`, default `60`):

- **Qodo review note edits**: GitLab `Note Hook` fires on note creation, not when Qodo edits its existing `"Qodo is busy working"` placeholder note into the final review.
- **Bugbot clean commit statuses**: Cursor Bugbot posts a commit status (`cursor-bugbot`) and posts no MR note when it finds no issues; external commit status updates may not trigger a `Pipeline Hook`.
- **Safety recheck** (`--safety-recheck-seconds`, default `180`): guards against dropped deliveries while waiting on CI.

## Switching to polling fallback

- **Automatic fallback (default)**: if AWS SQS/SNS setup or `receive-message` fails (for example, expired AWS SSO credentials), `mr_watch_events.py` logs a warning to stderr and switches automatically to polling `mr_readiness_check.py` every 45 seconds (`watcher.mode = "polling_fallback"`).
- **Fail-fast mode**: pass `--no-fallback` to exit with code `2` and print the exact polling command instead of falling back automatically.
- **Manual switch to standalone polling**: stop `mr_watch_events.py` (so the per-MR lock is released) and run `gitlab-mr-watch-and-fix` directly:

```bash
python3 ~/.agents/skills/gitlab-mr-watch-and-fix/scripts/mr_readiness_check.py \
  --project "org%2Fgroup%2Fproject" --iid "$IID" --wait --max-wait-seconds 480
```
