#!/usr/bin/env python3
"""Check whether one GitLab merge request is ready for human review.

Answers "is this MR ready for human review?" from the GitLab API alone:
the head pipeline on the current head SHA, failed jobs, unresolved threads,
unanswered comments, the Security Gate note, and head-commit reviews from Qodo
and Bugbot. Drafts are preserved.

Prints one JSON verdict on stdout. Exit codes:
  0   ready_for_human_review
  10  action_required   (the `actions` list says what to do next)
  20  pending           (CI or the automated review is still running)
  30  draft_preserved   (the draft's other checks have been handled)
  2   error             (GitLab API or usage error)

`--wait` polls until the verdict is not pending or `--max-wait-seconds` passes,
so one foreground call blocks while CI runs instead of the agent sleeping.
Read-only: it never comments, pushes, or changes the MR.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXIT_READY_FOR_HUMAN_REVIEW = 0
EXIT_ACTION_REQUIRED = 10
EXIT_PENDING = 20
EXIT_DRAFT_PRESERVED = 30
EXIT_ERROR = 2

PIPELINE_RUNNING_STATES = {
    "created",
    "waiting_for_resource",
    "preparing",
    "pending",
    "running",
    "scheduled",
    "waiting_for_callback",
}

# Bot accounts on gitlab.com: group/project access tokens and service accounts.
GITLAB_BOT_USERNAME_PATTERN = re.compile(r"^(service_account_|group_\d+_bot_|project_\d+_bot_)")
QODO_REVIEW_MARKER = "Code Review by Qodo"
QODO_REVIEW_COMMIT_PATTERN = re.compile(r"<!--\s+https?://[^\s<>]+/commit/([a-f0-9]{40})\s+-->")
QODO_REVIEW_HISTORY_PATTERN = re.compile(
    r"<!-- qodo-previous-reviews:start -->.*?<!-- qodo-previous-reviews:end -->", re.DOTALL
)
BUGBOT_STATUS_NAMES = {"cursor bugbot", "cursor-bugbot", "cursor-bugbot/review"}
# Qodo posts this placeholder when a review starts; the real review comes in later notes.
QODO_BUSY_MARKER = "<h3>Qodo is busy working</h3>"
# Aircall's Qodo service account (same in every aircall/* project); other accounts are learned from notes.
KNOWN_QODO_USERNAMES = frozenset({"service_account_group_8284447_d8d407ec69bdba6023f9557765ec3488"})
AGENTIC_REVIEW_COMMAND_PATTERN = re.compile(r"^\s*/agentic_review\b")
BUGBOT_REVIEW_COMMAND_PATTERN = re.compile(r"\s*(?:bugbot run|cursor review)\s*$", re.IGNORECASE)
# GitLab quick actions and bot commands (`/agentic_review`, `/approve`, ...) are commands, not comments to answer.
QUICK_ACTION_COMMENT_PATTERN = re.compile(r"^\s*/[a-z_]+\b[^\n]*$")
MARKED_READY_SYSTEM_NOTE = "marked this merge request as **ready**"
SECURITY_GATE_PREFIX = "# Security Gate"


def parse_gitlab_time(value: str) -> datetime:
    """Parses a GitLab ISO 8601 timestamp into an aware UTC datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def is_gitlab_bot_username(username: str) -> bool:
    """Tells whether a GitLab username is a bot account (access token or service account)."""
    return bool(GITLAB_BOT_USERNAME_PATTERN.match(username or ""))


def note_author_username(note: dict[str, Any]) -> str:
    return (note.get("author") or {}).get("username") or ""


def find_qodo_usernames(notes: list[dict[str, Any]]) -> set[str]:
    """Identify accounts that can post Qodo reviews."""
    return set(KNOWN_QODO_USERNAMES) | {
        note_author_username(note)
        for note in notes
        if not note.get("system")
        and is_gitlab_bot_username(note_author_username(note))
        and QODO_REVIEW_MARKER in (note.get("body") or "")
    }


def head_review_window(snapshot: dict[str, Any]) -> datetime | None:
    """Start the automatic review window when GitLab sees the head or marks the MR ready."""
    head_version = snapshot.get("head_version") or {}
    if head_version.get("head_commit_sha") != snapshot["mr"].get("sha") or not head_version.get("created_at"):
        return None
    review_start_times = [parse_gitlab_time(head_version["created_at"])]
    review_start_times.extend(
        parse_gitlab_time(note["created_at"])
        for note in snapshot["notes"]
        if note.get("system") and MARKED_READY_SYSTEM_NOTE in (note.get("body") or "")
    )
    return max(review_start_times)


def qodo_reviewed_head(notes: list[dict[str, Any]], head_sha: str | None) -> bool:
    """A completed Qodo review identifies its head in a commit footer on the current review."""
    qodo_usernames = find_qodo_usernames(notes)
    for note in notes:
        body = note.get("body") or ""
        if (
            note.get("system")
            or note_author_username(note) not in qodo_usernames
            or QODO_REVIEW_MARKER not in body
            or QODO_BUSY_MARKER in body
        ):
            continue
        current_review = QODO_REVIEW_HISTORY_PATTERN.sub("", body)
        commit_links = QODO_REVIEW_COMMIT_PATTERN.findall(current_review)
        if commit_links and commit_links[-1] == head_sha:
            return True
    return False


def bot_review_state(
    reviewed: bool,
    notes: list[dict[str, Any]],
    command: re.Pattern[str],
    automatic_since: datetime | None,
    now: datetime,
    timeout_seconds: int,
) -> str:
    """Decide whether a current-head review is complete, due for a manual request, or blocked."""
    if reviewed:
        return "reviewed"
    if automatic_since is None:
        return "waiting"
    requests = [
        parse_gitlab_time(note["created_at"])
        for note in notes
        if not note.get("system") and command.match(note.get("body") or "")
    ]
    latest_request = max(requests, default=None)
    requested_for_head = latest_request is not None and latest_request >= automatic_since
    since = latest_request if requested_for_head else automatic_since
    if (now - since).total_seconds() < timeout_seconds:
        return "waiting"
    return "timed_out" if requested_for_head else "request_needed"


def summarize_unresolved_threads(
    discussions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Every open resolvable discussion, bot or human, any severity."""
    threads = []
    for discussion in discussions:
        notes = [note for note in discussion.get("notes", []) if not note.get("system")]
        resolvable = [note for note in notes if note.get("resolvable")]
        if not resolvable or all(note.get("resolved") for note in resolvable):
            continue
        first = notes[0]
        position = first.get("position") or {}
        threads.append(
            {
                "discussion_id": discussion.get("id"),
                "author": note_author_username(first),
                "bot": is_gitlab_bot_username(note_author_username(first)),
                "file": position.get("new_path") or position.get("old_path"),
                "line": position.get("new_line") or position.get("old_line"),
                "body": (first.get("body") or "")[:600],
                "replies": len(notes) - 1,
                "last_author": note_author_username(notes[-1]),
            }
        )
    return threads


def find_unanswered_human_comments(
    mr: dict[str, Any], notes: list[dict[str, Any]], operator: str | None = None
) -> list[dict[str, Any]]:
    """Plain (non-thread) comments from other humans posted after the last note of the people driving the MR.

    The drivers are the MR author and `operator`, the account running this check: on an MR a bot opened
    (Renovate), the operator answers comments, and its own notes are not comments awaiting a reply.
    """
    drivers = {note_author_username(mr)} | ({operator} if operator else set())
    author_note_times = [
        parse_gitlab_time(note["created_at"])
        for note in notes
        if not note.get("system")
        and note_author_username(note) in drivers
        and not QUICK_ACTION_COMMENT_PATTERN.match(note.get("body") or "")
        and not BUGBOT_REVIEW_COMMAND_PATTERN.match(note.get("body") or "")
    ]
    last_author_note = max(author_note_times) if author_note_times else None
    unanswered = []
    for note in notes:
        username = note_author_username(note)
        if (
            note.get("system")
            or note.get("resolvable")
            or username in drivers
            or is_gitlab_bot_username(username)
            or QUICK_ACTION_COMMENT_PATTERN.match(note.get("body") or "")
            or BUGBOT_REVIEW_COMMAND_PATTERN.match(note.get("body") or "")
        ):
            continue
        created = parse_gitlab_time(note["created_at"])
        if last_author_note is None or created > last_author_note:
            unanswered.append(
                {"id": note.get("id"), "author": username, "body": (note.get("body") or "")[:600]}
            )
    return unanswered


def latest_security_gate_result(notes: list[dict[str, Any]]) -> str | None:
    """PASSED or FAILED from the newest Security Gate note, None when it never posted."""
    gate_notes = [
        note
        for note in notes
        if not note.get("system") and (note.get("body") or "").startswith(SECURITY_GATE_PREFIX)
    ]
    if not gate_notes:
        return None
    newest = max(gate_notes, key=lambda note: parse_gitlab_time(note["created_at"]))
    return "FAILED" if "FAILED" in newest["body"].splitlines()[0] else "PASSED"


def evaluate_mr_readiness(
    snapshot: dict[str, Any],
    now: datetime,
    automated_review_timeout_seconds: int,
    *,
    require_bugbot: bool = False,
) -> dict[str, Any]:
    """Evaluate CI, bot reviews and feedback for one GitLab MR snapshot.

    For ready MRs, `head_version` identifies when GitLab received the current
    revision and `head_commit_statuses` is ordered most recent first.
    """
    mr = snapshot["mr"]
    mr_state = (mr.get("state") or "").lower()
    if mr_state in {"merged", "closed"}:
        return {
            "verdict": mr_state,
            "mr": {
                "iid": mr.get("iid"),
                "web_url": mr.get("web_url"),
                "state": mr_state,
                "draft": mr.get("draft"),
                "head_sha": mr.get("sha"),
                "source_branch": mr.get("source_branch"),
                "target_branch": mr.get("target_branch"),
                "detailed_merge_status": mr.get("detailed_merge_status"),
            },
            "pipeline": {"id": None, "sha": None, "status": None, "web_url": None},
            "pipeline_green": False,
            "security_gate": None,
            "automated_reviews": {},
            "approvals": {"required": 0, "left": 0, "approved_by": []},
            "actions": [],
            "waiting_on": [],
            "awaiting_reviewer": [],
            "warnings": [],
            "checked_at": now.isoformat(),
        }

    notes = snapshot["notes"]
    actions: list[dict[str, Any]] = []
    waiting: list[str] = []
    warnings: list[str] = []

    head_sha = mr.get("sha")
    pipeline = mr.get("head_pipeline") or None
    pipeline_report: dict[str, Any] = {"id": None, "sha": None, "status": None, "web_url": None}
    pipeline_green = False
    if pipeline is None:
        waiting.append("no pipeline exists for this MR yet")
    else:
        pipeline_report = {
            "id": pipeline.get("id"),
            "sha": pipeline.get("sha"),
            "status": pipeline.get("status"),
            "web_url": pipeline.get("web_url"),
        }
        status = pipeline.get("status")
        jobs = snapshot.get("pipeline_jobs") or []
        failed_required = [
            job for job in jobs if job.get("status") == "failed" and not job.get("allow_failure")
        ]
        failed_optional = [job for job in jobs if job.get("status") == "failed" and job.get("allow_failure")]
        blocking_manual = [
            job for job in jobs if job.get("status") == "manual" and not job.get("allow_failure")
        ]
        # Merged-results pipelines run on refs/merge-requests/<iid>/merge: their SHA is a
        # merge commit whose parents include the MR head.
        pipeline_tests_head = pipeline.get("sha") == head_sha or head_sha in (
            snapshot.get("head_pipeline_parent_shas") or []
        )
        if not pipeline_tests_head:
            waiting.append(
                f"head pipeline is for {str(pipeline.get('sha'))[:9]}, not head {str(head_sha)[:9]}"
            )
        elif status in PIPELINE_RUNNING_STATES:
            waiting.append(f"pipeline {pipeline.get('id')} is {status}")
        elif status == "success" or (status == "manual" and not blocking_manual):
            pipeline_green = True
        elif status == "failed":
            actions.append(
                {
                    "action": "fix_failed_jobs",
                    "jobs": [
                        {"name": job.get("name"), "stage": job.get("stage"), "web_url": job.get("web_url")}
                        for job in failed_required
                    ],
                }
            )
        elif status == "manual":
            actions.append(
                {
                    "action": "report_blocker",
                    "reason": "pipeline waits on manual jobs that are not allow_failure",
                    "jobs": [job.get("name") for job in blocking_manual],
                }
            )
        else:
            actions.append(
                {"action": "report_blocker", "reason": f"pipeline {pipeline.get('id')} is {status}"}
            )
        if failed_optional:
            warnings.append(
                "allow_failure jobs failed (check whether this change caused them): "
                + ", ".join(sorted(job.get("name") or "?" for job in failed_optional))
            )

    # Bot threads are always the agent's to close (fix, or decline with a reason, then resolve).
    # A human thread the MR author already answered waits on that reviewer, not on the agent.
    mr_author = note_author_username(mr)
    awaiting_reviewer: list[dict[str, Any]] = []
    threads_to_address: list[dict[str, Any]] = []
    for open_thread in summarize_unresolved_threads(snapshot["discussions"]):
        if (
            not open_thread["bot"]
            and open_thread["author"] != mr_author
            and open_thread["last_author"] == mr_author
        ):
            awaiting_reviewer.append(open_thread)
        else:
            threads_to_address.append(open_thread)
    if threads_to_address:
        actions.append({"action": "address_threads", "threads": threads_to_address})
    if awaiting_reviewer:
        warnings.append(
            f"{len(awaiting_reviewer)} human thread(s) answered, waiting on the reviewer to resolve"
        )

    unanswered_comments = find_unanswered_human_comments(mr, notes, snapshot.get("operator"))
    if unanswered_comments:
        actions.append({"action": "reply_to_comments", "comments": unanswered_comments})

    security_gate = latest_security_gate_result(notes)
    if security_gate == "FAILED":
        actions.append({"action": "fix_security_gate", "reason": "newest Security Gate note is FAILED"})

    if mr.get("has_conflicts"):
        target_branch = mr.get("target_branch") or "main"
        actions.append(
            {
                "action": "rebase_branch",
                "target_branch": target_branch,
                "reason": f"merge conflicts with {target_branch}: rebase onto origin/{target_branch}, resolve conflicts, and push with --force-with-lease",
            }
        )
    if mr.get("detailed_merge_status") == "need_rebase":
        warnings.append("target branch moved: a rebase is needed before merge (merge-time concern)")

    draft = mr.get("draft")
    reviews: dict[str, dict[str, str]] = {}
    if not draft:
        automatic_since = head_review_window(snapshot)
        bugbot_status = next(
            (
                status for status in snapshot.get("head_commit_statuses", [])
                if status.get("sha") == head_sha
                and (status.get("name") or "").lower() in BUGBOT_STATUS_NAMES
            ),
            {},
        )
        bot_checks = [
            ("Qodo", qodo_reviewed_head(notes, head_sha),
             AGENTIC_REVIEW_COMMAND_PATTERN, "request_qodo_review"),
        ]
        if require_bugbot:
            bot_checks.append(
                ("Bugbot", bugbot_status.get("status") == "success",
                 BUGBOT_REVIEW_COMMAND_PATTERN, "request_bugbot_review")
            )
        for bot, reviewed, command, action in bot_checks:
            state = bot_review_state(
                reviewed, notes, command, automatic_since, now, automated_review_timeout_seconds
            )
            reviews[bot.lower()] = {"state": state}
            if state == "waiting":
                waiting.append(f"{bot} review for head {head_sha} is not confirmed yet")
            elif state == "request_needed":
                actions.append({"action": action, "head_sha": head_sha})
            elif state == "timed_out":
                actions.append({
                    "action": "report_blocker",
                    "reason": f"{bot} review for head {head_sha} could not be verified after a manual request",
                })

    if actions:
        verdict = "action_required"
    elif waiting:
        verdict = "pending"
    elif draft:
        verdict = "draft_preserved"
    else:
        verdict = "ready_for_human_review"

    approvals = snapshot.get("approvals") or {}
    return {
        "verdict": verdict,
        "mr": {
            "iid": mr.get("iid"),
            "web_url": mr.get("web_url"),
            "draft": mr.get("draft"),
            "head_sha": head_sha,
            "source_branch": mr.get("source_branch"),
            "target_branch": mr.get("target_branch"),
            "detailed_merge_status": mr.get("detailed_merge_status"),
        },
        "pipeline": pipeline_report,
        "pipeline_green": pipeline_green,
        "security_gate": security_gate,
        "automated_reviews": reviews,
        "approvals": {
            "required": approvals.get("approvals_required"),
            "left": approvals.get("approvals_left"),
            "approved_by": [
                (entry.get("user") or {}).get("username") for entry in approvals.get("approved_by", [])
            ],
        },
        "actions": actions,
        "waiting_on": waiting,
        "awaiting_reviewer": awaiting_reviewer,
        "warnings": warnings,
        "checked_at": now.isoformat(),
    }


def glab_api_json(endpoint: str) -> Any:
    raw = subprocess.check_output(["glab", "api", endpoint], text=True, timeout=60)
    return json.loads(raw)


def glab_api_all_pages(endpoint: str) -> list[Any]:
    separator = "&" if "?" in endpoint else "?"
    items: list[Any] = []
    page = 1
    while True:
        batch = glab_api_json(f"{endpoint}{separator}per_page=100&page={page}")
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def fetch_mr_readiness_snapshot(project: str, iid: str) -> dict[str, Any]:
    """Reads everything `evaluate_mr_readiness` needs from the GitLab API."""
    base = f"projects/{project}/merge_requests/{iid}"
    mr = glab_api_json(base)
    pipeline = mr.get("head_pipeline") or None
    pipeline_jobs = None
    head_pipeline_parent_shas: list[str] = []
    if pipeline and pipeline.get("id"):
        pipeline_jobs = glab_api_all_pages(f"projects/{project}/pipelines/{pipeline['id']}/jobs")
        if pipeline.get("sha") != mr.get("sha"):
            commit = glab_api_json(f"projects/{project}/repository/commits/{pipeline['sha']}")
            head_pipeline_parent_shas = commit.get("parent_ids") or []
    head_versions = []
    head_commit_statuses = []
    if not mr.get("draft") and mr.get("sha"):
        head_versions = glab_api_json(f"{base}/versions?per_page=1")
        head_commit_statuses = glab_api_all_pages(
            f"projects/{project}/repository/commits/{mr['sha']}/statuses?sort=desc"
        )
    return {
        "mr": mr,
        "head_version": next(iter(head_versions), None),
        "head_commit_statuses": head_commit_statuses,
        "head_pipeline_parent_shas": head_pipeline_parent_shas,
        "notes": glab_api_all_pages(f"{base}/notes?sort=asc"),
        "discussions": glab_api_all_pages(f"{base}/discussions"),
        "pipeline_jobs": pipeline_jobs,
        "approvals": glab_api_json(f"{base}/approvals"),
        "operator": glab_api_json("user").get("username"),
    }


def exit_code_for_verdict(verdict: str) -> int:
    return {
        "ready_for_human_review": EXIT_READY_FOR_HUMAN_REVIEW,
        "merged": EXIT_READY_FOR_HUMAN_REVIEW,
        "closed": EXIT_READY_FOR_HUMAN_REVIEW,
        "action_required": EXIT_ACTION_REQUIRED,
        "pending": EXIT_PENDING,
        "draft_preserved": EXIT_DRAFT_PRESERVED,
    }[verdict]


DEFAULT_LOCK_DIR = Path.home() / ".cache" / "gitlab-mr-watch" / "locks"


@contextlib.contextmanager
def acquire_mr_lock(lock_dir: Path, project: str, iid: str):
    """Ensure only one watcher (--wait or event-driven) watches a given MR at a time."""
    lock_dir.mkdir(parents=True, exist_ok=True)
    decoded = urllib.parse.unquote(project).strip("/")
    safe_project = re.sub(r"[^a-zA-Z0-9._-]+", "_", decoded)
    path = lock_dir / f"{safe_project}__mr_{iid}.lock"
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            holder = ""
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                holder = os.read(fd, 512).decode("utf-8", errors="replace").strip()
            except OSError:
                pass
            raise RuntimeError(
                f"Another watcher already holds lock {path}" + (f" ({holder})" if holder else "")
            ) from exc
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(
            fd,
            json.dumps(
                {
                    "pid": os.getpid(),
                    "mode": "polling",
                    "project": decoded,
                    "iid": str(iid),
                    "started_at": time.time(),
                }
            ).encode("utf-8"),
        )
        yield path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check whether a GitLab MR is ready for human review.")
    parser.add_argument(
        "--project", required=True, help="URL-encoded project path, e.g. aircall%%2Fclients%%2Fdashboard-v4"
    )
    parser.add_argument("--iid", required=True, help="Merge request IID")
    parser.add_argument("--wait", action="store_true", help="Poll until the verdict is not pending")
    parser.add_argument(
        "--max-wait-seconds",
        type=int,
        default=480,
        help="Upper bound for --wait (keep under the agent's tool timeout)",
    )
    parser.add_argument("--interval-seconds", type=int, default=45)
    parser.add_argument(
        "--automated-review-timeout-seconds",
        type=int,
        default=900,
        help="Seconds to allow automatic reviews and then each manual review request (0: act immediately)",
    )
    parser.add_argument("--lock-dir", default=str(DEFAULT_LOCK_DIR))
    parser.add_argument("--no-lock", action="store_true", help="Disable per-MR exclusive lock when using --wait")
    parser.add_argument(
        "--require-bugbot",
        action="store_true",
        help="Require a Cursor Bugbot success commit status on head (default: off; posted Bugbot threads still apply)",
    )
    parser.add_argument(
        "--no-bugbot",
        action="store_true",
        help="Deprecated no-op (Bugbot commit status gating is opt-in via --require-bugbot)",
    )
    args = parser.parse_args()
    if args.interval_seconds <= 0 or args.max_wait_seconds < 0 or args.automated_review_timeout_seconds < 0:
        parser.error("interval must be positive and wait limits non-negative")

    lock_ctx = (
        acquire_mr_lock(Path(args.lock_dir), args.project, args.iid)
        if args.wait and not args.no_lock
        else contextlib.nullcontext()
    )
    try:
        with lock_ctx:
            return _run_check_loop(args)
    except RuntimeError as error:
        print(json.dumps({"verdict": "error", "error": str(error)}))
        return EXIT_ERROR


def _run_check_loop(args: argparse.Namespace) -> int:
    deadline = time.monotonic() + args.max_wait_seconds
    consecutive_errors = 0
    while True:
        try:
            snapshot = fetch_mr_readiness_snapshot(args.project, args.iid)
            consecutive_errors = 0
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            consecutive_errors += 1
            if not args.wait or consecutive_errors >= 3 or time.monotonic() >= deadline:
                print(json.dumps({"verdict": "error", "error": f"MR readiness fetch failed: {error}"}))
                return EXIT_ERROR
            time.sleep(min(args.interval_seconds, max(1.0, deadline - time.monotonic())))
            continue

        result = evaluate_mr_readiness(
            snapshot,
            datetime.now(timezone.utc),
            args.automated_review_timeout_seconds,
            require_bugbot=bool(args.require_bugbot and not args.no_bugbot),
        )
        if not args.wait or result["verdict"] != "pending" or time.monotonic() >= deadline:
            print(json.dumps(result, indent=2))
            return exit_code_for_verdict(result["verdict"])
        print(f"pending: {'; '.join(result['waiting_on'])}", file=sys.stderr, flush=True)
        time.sleep(min(args.interval_seconds, max(1.0, deadline - time.monotonic())))


if __name__ == "__main__":
    sys.exit(main())
