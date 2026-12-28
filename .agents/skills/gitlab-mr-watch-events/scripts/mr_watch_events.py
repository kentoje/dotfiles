#!/usr/bin/env python3
"""Event-driven GitLab MR readiness watcher backed by AWS SNS/SQS.

Runs the shared `mr_readiness_check.py` (without `--wait`) once at startup,
then waits on a per-MR filtered SQS queue (subscribed to the shared webhook
receiver SNS topic) or until the next bot review deadline / timed recheck.

On every wake-up, invokes `mr_readiness_check.py` without `--wait` so the
verdict is always evaluated against the live GitLab head SHA.

Exit codes match `mr_readiness_check.py`:
  0   ready_for_human_review
  10  action_required
  20  pending
  30  draft_preserved
  2   error (API unreachable, lock conflict, or queue error with --no-fallback)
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
from pathlib import Path
from typing import Any

EXIT_READY_FOR_HUMAN_REVIEW = 0
EXIT_ACTION_REQUIRED = 10
EXIT_PENDING = 20
EXIT_DRAFT_PRESERVED = 30
EXIT_ERROR = 2

DEFAULT_CHECKER_PATH = (
    Path.home() / ".agents" / "skills" / "gitlab-mr-watch-and-fix" / "scripts" / "mr_readiness_check.py"
)
DEFAULT_LOCK_DIR = Path.home() / ".cache" / "gitlab-mr-watch" / "locks"
DEFAULT_AWS_REGION = os.environ.get("GITLAB_MR_WATCH_AWS_REGION", "us-west-2")
DEFAULT_AWS_PROFILE = os.environ.get("GITLAB_MR_WATCH_AWS_PROFILE", "")
DEFAULT_SNS_TOPIC_ARN = os.environ.get("GITLAB_MR_WATCH_SNS_TOPIC_ARN", "")


def decode_project_path(project: str) -> str:
    return urllib.parse.unquote(project).strip("/")


def encode_project_path(project: str) -> str:
    return urllib.parse.quote(decode_project_path(project), safe="")


def lock_file_path(lock_dir: Path, project: str, iid: str) -> Path:
    safe_project = re.sub(r"[^a-zA-Z0-9._-]+", "_", decode_project_path(project))
    return lock_dir / f"{safe_project}__mr_{iid}.lock"


@contextlib.contextmanager
def acquire_mr_lock(lock_dir: Path, project: str, iid: str, mode: str = "events"):
    """Ensure only one watcher process can watch/act on a given MR at a time."""
    lock_dir.mkdir(parents=True, exist_ok=True)
    path = lock_file_path(lock_dir, project, iid)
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
        payload = json.dumps(
            {
                "pid": os.getpid(),
                "mode": mode,
                "project": decode_project_path(project),
                "iid": str(iid),
                "started_at": time.time(),
            }
        )
        os.write(fd, payload.encode("utf-8"))
        yield path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def run_shared_checker(
    checker_path: Path,
    project: str,
    iid: str,
    automated_review_timeout_seconds: int,
    *,
    require_bugbot: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Run mr_readiness_check.py without --wait and parse its JSON verdict."""
    cmd = [
        sys.executable,
        str(checker_path),
        "--project",
        encode_project_path(project),
        "--iid",
        str(iid),
        "--automated-review-timeout-seconds",
        str(automated_review_timeout_seconds),
    ]
    if require_bugbot:
        cmd.append("--require-bugbot")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    stdout = (proc.stdout or "").strip()
    if not stdout:
        return EXIT_ERROR, {
            "verdict": "error",
            "error": f"Shared checker exited {proc.returncode} with empty output: {(proc.stderr or '').strip()}",
        }
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        return EXIT_ERROR, {
            "verdict": "error",
            "error": f"Shared checker returned invalid JSON ({exc}): {stdout[:300]}",
        }
    return proc.returncode, data


def aws_json(
    args: list[str],
    *,
    region: str,
    profile: str | None,
    timeout: int = 35,
) -> Any:
    cmd = ["aws", *args, "--region", region, "--output", "json"]
    if profile:
        cmd.extend(["--profile", profile])
    raw = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE, timeout=timeout)
    return json.loads(raw) if raw.strip() else {}


def queue_name_for_mr(project_path: str, iid: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", project_path.lower()).strip("-")
    suffix = f"-mr-{iid}"
    max_slug_len = 80 - len("gitlab-mr-watch-") - len(suffix)
    return f"gitlab-mr-watch-{slug[:max_slug_len].rstrip('-')}{suffix}"


def ensure_mr_queue_subscription(
    *,
    sns_topic_arn: str,
    project_path: str,
    iid: str,
    source_branch: str | None,
    region: str,
    profile: str | None,
) -> str:
    """Create or reuse a per-MR SQS queue subscribed to SNS with a strict routing_key filter."""
    q_name = queue_name_for_mr(project_path, iid)
    create_res = aws_json(
        [
            "sqs",
            "create-queue",
            "--queue-name",
            q_name,
            "--attributes",
            json.dumps(
                {
                    "MessageRetentionPeriod": "3600",
                    "ReceiveMessageWaitTimeSeconds": "20",
                    "VisibilityTimeout": "60",
                }
            ),
            "--tags",
            json.dumps(
                {
                    "ManagedBy": "gitlab-mr-watch-events",
                    "Project": project_path,
                    "MrIid": str(iid),
                }
            ),
        ],
        region=region,
        profile=profile,
    )
    queue_url = create_res["QueueUrl"]

    attrs = aws_json(
        [
            "sqs",
            "get-queue-attributes",
            "--queue-url",
            queue_url,
            "--attribute-names",
            "QueueArn",
        ],
        region=region,
        profile=profile,
    )["Attributes"]
    queue_arn = attrs["QueueArn"]

    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "AllowSNSPublish",
                "Effect": "Allow",
                "Principal": {"Service": "sns.amazonaws.com"},
                "Action": "sqs:SendMessage",
                "Resource": queue_arn,
                "Condition": {"ArnEquals": {"aws:SourceArn": sns_topic_arn}},
            }
        ],
    }
    aws_json(
        [
            "sqs",
            "set-queue-attributes",
            "--queue-url",
            queue_url,
            "--attributes",
            json.dumps({"Policy": json.dumps(policy)}),
        ],
        region=region,
        profile=profile,
    )

    routing_keys = [f"{project_path}#mr#{iid}"]
    if source_branch:
        routing_keys.append(f"{project_path}#branch#{source_branch}")

    filter_policy = {"routing_key": routing_keys}
    sub_res = aws_json(
        [
            "sns",
            "subscribe",
            "--topic-arn",
            sns_topic_arn,
            "--protocol",
            "sqs",
            "--notification-endpoint",
            queue_arn,
            "--attributes",
            json.dumps(
                {
                    "RawMessageDelivery": "true",
                    "FilterPolicy": json.dumps(filter_policy),
                }
            ),
        ],
        region=region,
        profile=profile,
    )
    sub_arn = sub_res.get("SubscriptionArn")
    if sub_arn and sub_arn != "pending confirmation":
        # Ensure filter policy is up to date if the subscription already existed.
        aws_json(
            [
                "sns",
                "set-subscription-attributes",
                "--subscription-arn",
                sub_arn,
                "--attribute-name",
                "FilterPolicy",
                "--attribute-value",
                json.dumps(filter_policy),
            ],
            region=region,
            profile=profile,
        )
    return queue_url


def receive_and_drain_events(
    *,
    queue_url: str,
    wait_seconds: int,
    seen_uuids: set[str],
    region: str,
    profile: str | None,
) -> list[dict[str, Any]]:
    """Long-poll SQS once, then drain any immediate burst and deduplicate by event_uuid."""
    events: list[dict[str, Any]] = []
    poll_wait = max(0, min(20, int(wait_seconds)))

    for attempt in range(5):
        current_wait = poll_wait if attempt == 0 else 0
        res = aws_json(
            [
                "sqs",
                "receive-message",
                "--queue-url",
                queue_url,
                "--max-number-of-messages",
                "10",
                "--wait-time-seconds",
                str(current_wait),
            ],
            region=region,
            profile=profile,
            timeout=current_wait + 20,
        )
        messages = res.get("Messages") or []
        if not messages:
            break

        for msg in messages:
            receipt = msg.get("ReceiptHandle")
            body_raw = msg.get("Body") or "{}"
            try:
                body = json.loads(body_raw)
            except json.JSONDecodeError:
                body = {"raw": body_raw}

            event_uuid = body.get("event_uuid") or msg.get("MessageId")
            if event_uuid not in seen_uuids:
                if event_uuid:
                    seen_uuids.add(event_uuid)
                events.append(body)

            if receipt:
                try:
                    aws_json(
                        [
                            "sqs",
                            "delete-message",
                            "--queue-url",
                            queue_url,
                            "--receipt-handle",
                            receipt,
                        ],
                        region=region,
                        profile=profile,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass

        if len(messages) < 10:
            break

    return events


def is_waiting_on_bot_reviews(result: dict[str, Any]) -> bool:
    reviews = result.get("automated_reviews") or {}
    return any((info or {}).get("state") == "waiting" for info in reviews.values())


def compute_next_recheck_seconds(
    result: dict[str, Any],
    *,
    bot_recheck_seconds: int,
    safety_recheck_seconds: int,
) -> float:
    """Return how long to wait before a timed recheck if no webhook arrives.

    Waiting on Qodo (note edits do not emit GitLab Note Hooks) or Bugbot
    (commit statuses with no findings may not emit Pipeline Hooks) uses the
    shorter bot_recheck_seconds window.
    """
    if is_waiting_on_bot_reviews(result):
        return float(bot_recheck_seconds)
    return float(safety_recheck_seconds)


def watch_mr_events(args: argparse.Namespace) -> int:
    project_path = decode_project_path(args.project)
    checker_path = Path(args.checker_path)
    if not checker_path.is_file():
        print(json.dumps({"verdict": "error", "error": f"Shared checker not found: {checker_path}"}))
        return EXIT_ERROR

    lock_ctx = (
        contextlib.nullcontext()
        if args.no_lock
        else acquire_mr_lock(Path(args.lock_dir), project_path, args.iid, mode="events")
    )

    try:
        with lock_ctx:
            return _watch_loop(args, project_path, checker_path)
    except RuntimeError as exc:
        print(json.dumps({"verdict": "error", "error": str(exc)}))
        return EXIT_ERROR


def _watch_loop(args: argparse.Namespace, project_path: str, checker_path: Path) -> int:
    deadline = time.monotonic() + args.max_wait_seconds
    seen_uuids: set[str] = set()
    observed_events: list[dict[str, Any]] = []
    rechecks = 0
    fallback_used = False
    fallback_reason: str | None = None
    last_wake_reason = "startup"

    # 1. Always run the shared readiness checker once at startup.
    require_bugbot = bool(getattr(args, "require_bugbot", False) and not getattr(args, "no_bugbot", False))
    code, result = run_shared_checker(
        checker_path,
        project_path,
        args.iid,
        args.automated_review_timeout_seconds,
        require_bugbot=require_bugbot,
    )
    if code != EXIT_PENDING or args.max_wait_seconds == 0 or time.monotonic() >= deadline:
        return _emit_result(
            code,
            result,
            mode="events",
            observed_events=observed_events,
            rechecks=rechecks,
            wake_reason=last_wake_reason,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            queue_url=None,
        )

    source_branch = (result.get("mr") or {}).get("source_branch")
    queue_url: str | None = args.queue_url

    if not queue_url:
        try:
            if not args.sns_topic_arn:
                raise ValueError(
                    "GITLAB_MR_WATCH_SNS_TOPIC_ARN (or --sns-topic-arn) is not set"
                )
            queue_url = ensure_mr_queue_subscription(
                sns_topic_arn=args.sns_topic_arn,
                project_path=project_path,
                iid=args.iid,
                source_branch=source_branch,
                region=args.aws_region,
                profile=args.aws_profile or None,
            )
            print(f"subscribed per-MR queue: {queue_url}", file=sys.stderr, flush=True)
        except (OSError, subprocess.SubprocessError, KeyError, ValueError, json.JSONDecodeError) as exc:
            fallback_reason = f"queue setup failed: {exc}"
            if not args.fallback_to_polling:
                return _emit_result(
                    EXIT_ERROR,
                    {
                        "verdict": "error",
                        "error": fallback_reason,
                        "fallback_command": (
                            f"python3 {checker_path} --project {encode_project_path(project_path)} "
                            f"--iid {args.iid} --wait --max-wait-seconds {args.max_wait_seconds}"
                        ),
                    },
                    mode="events",
                    observed_events=observed_events,
                    rechecks=rechecks,
                    wake_reason="queue_error",
                    fallback_used=False,
                    fallback_reason=fallback_reason,
                    queue_url=None,
                )
            fallback_used = True
            print(f"warning: {fallback_reason}; falling back to polling", file=sys.stderr, flush=True)

    consecutive_checker_errors = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return _emit_result(
                code,
                result,
                mode="polling_fallback" if fallback_used else "events",
                observed_events=observed_events,
                rechecks=rechecks,
                wake_reason="deadline",
                fallback_used=fallback_used,
                fallback_reason=fallback_reason,
                queue_url=queue_url,
            )

        print(
            f"pending ({'polling_fallback' if fallback_used else 'events'}): "
            + "; ".join(result.get("waiting_on") or []),
            file=sys.stderr,
            flush=True,
        )

        if fallback_used:
            sleep_for = min(float(args.poll_interval_seconds), max(1.0, remaining))
            time.sleep(sleep_for)
            last_wake_reason = "polling_interval"
            rechecks += 1
        else:
            recheck_interval = compute_next_recheck_seconds(
                result,
                bot_recheck_seconds=args.bot_recheck_seconds,
                safety_recheck_seconds=args.safety_recheck_seconds,
            )
            recheck_deadline = min(deadline, time.monotonic() + recheck_interval)
            woke_by_event = False

            while time.monotonic() < recheck_deadline:
                slice_wait = min(20, max(1, int(recheck_deadline - time.monotonic())))
                try:
                    batch = receive_and_drain_events(
                        queue_url=queue_url or "",
                        wait_seconds=slice_wait,
                        seen_uuids=seen_uuids,
                        region=args.aws_region,
                        profile=args.aws_profile or None,
                    )
                except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
                    fallback_reason = f"queue receive failed: {exc}"
                    if not args.fallback_to_polling:
                        return _emit_result(
                            EXIT_ERROR,
                            {
                                "verdict": "error",
                                "error": fallback_reason,
                                "fallback_command": (
                                    f"python3 {checker_path} --project {encode_project_path(project_path)} "
                                    f"--iid {args.iid} --wait --max-wait-seconds {args.max_wait_seconds}"
                                ),
                            },
                            mode="events",
                            observed_events=observed_events,
                            rechecks=rechecks,
                            wake_reason="queue_error",
                            fallback_used=False,
                            fallback_reason=fallback_reason,
                            queue_url=queue_url,
                        )
                    fallback_used = True
                    print(
                        f"warning: {fallback_reason}; falling back to polling",
                        file=sys.stderr,
                        flush=True,
                    )
                    break

                if batch:
                    for ev in batch:
                        observed_events.append(
                            {
                                "event_uuid": ev.get("event_uuid"),
                                "event_type": ev.get("event_type"),
                                "action": ev.get("action"),
                                "head_sha": ev.get("head_sha"),
                                "received_at": ev.get("received_at"),
                            }
                        )
                    summary = ", ".join(
                        f"{ev.get('event_type')}:{ev.get('action')}" for ev in batch
                    )
                    print(f"woke on {len(batch)} event(s): {summary}", file=sys.stderr, flush=True)
                    last_wake_reason = f"event:{batch[-1].get('event_type')}"
                    woke_by_event = True
                    break

            if not woke_by_event and not fallback_used:
                rechecks += 1
                last_wake_reason = (
                    "bot_review_recheck" if is_waiting_on_bot_reviews(result) else "safety_recheck"
                )
                print(f"woke on timed recheck ({last_wake_reason})", file=sys.stderr, flush=True)
            elif fallback_used:
                last_wake_reason = "polling_fallback_switch"

        code, result = run_shared_checker(
            checker_path,
            project_path,
            args.iid,
            args.automated_review_timeout_seconds,
            require_bugbot=require_bugbot,
        )
        if code == EXIT_ERROR:
            consecutive_checker_errors += 1
            if consecutive_checker_errors >= 3 or time.monotonic() >= deadline:
                return _emit_result(
                    EXIT_ERROR,
                    result,
                    mode="polling_fallback" if fallback_used else "events",
                    observed_events=observed_events,
                    rechecks=rechecks,
                    wake_reason=last_wake_reason,
                    fallback_used=fallback_used,
                    fallback_reason=fallback_reason,
                    queue_url=queue_url,
                )
            continue

        consecutive_checker_errors = 0
        if code != EXIT_PENDING or time.monotonic() >= deadline:
            return _emit_result(
                code,
                result,
                mode="polling_fallback" if fallback_used else "events",
                observed_events=observed_events,
                rechecks=rechecks,
                wake_reason=last_wake_reason,
                fallback_used=fallback_used,
                fallback_reason=fallback_reason,
                queue_url=queue_url,
            )


def _emit_result(
    code: int,
    result: dict[str, Any],
    *,
    mode: str,
    observed_events: list[dict[str, Any]],
    rechecks: int,
    wake_reason: str,
    fallback_used: bool,
    fallback_reason: str | None,
    queue_url: str | None,
) -> int:
    output = dict(result)
    output["watcher"] = {
        "mode": mode,
        "queue_url": queue_url,
        "events_received": len(observed_events),
        "events": observed_events[-20:],
        "timed_rechecks": rechecks,
        "last_wake_reason": wake_reason,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
    }
    print(json.dumps(output, indent=2))
    return code


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Event-driven GitLab MR watcher backed by SNS/SQS with polling fallback."
    )
    parser.add_argument(
        "--project",
        required=True,
        help="GitLab project path (plain or URL-encoded), e.g. org/group/project",
    )
    parser.add_argument("--iid", required=True, help="Merge request IID")
    parser.add_argument(
        "--max-wait-seconds",
        type=int,
        default=480,
        help="Upper bound for waiting (keep under the agent tool timeout)",
    )
    parser.add_argument(
        "--automated-review-timeout-seconds",
        type=int,
        default=900,
        help="Seconds to allow automatic reviews and then each manual request",
    )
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
    parser.add_argument(
        "--bot-recheck-seconds",
        type=int,
        default=60,
        help="Timed recheck interval while waiting on Qodo/Bugbot confirmation",
    )
    parser.add_argument(
        "--safety-recheck-seconds",
        type=int,
        default=180,
        help="Safety timed recheck interval when waiting on CI with no webhook",
    )
    parser.add_argument(
        "--poll-interval-seconds",
        type=int,
        default=45,
        help="Polling interval used if falling back to polling",
    )
    parser.add_argument(
        "--sns-topic-arn",
        default=DEFAULT_SNS_TOPIC_ARN,
        help="SNS topic ARN for GitLab webhook events",
    )
    parser.add_argument(
        "--queue-url",
        default=None,
        help="Optional pre-existing SQS queue URL (skips auto-provisioning)",
    )
    parser.add_argument("--aws-region", default=DEFAULT_AWS_REGION)
    parser.add_argument("--aws-profile", default=DEFAULT_AWS_PROFILE)
    parser.add_argument("--checker-path", default=str(DEFAULT_CHECKER_PATH))
    parser.add_argument("--lock-dir", default=str(DEFAULT_LOCK_DIR))
    parser.add_argument("--no-lock", action="store_true", help="Disable per-MR exclusive lock")
    parser.add_argument(
        "--no-fallback",
        dest="fallback_to_polling",
        action="store_false",
        help="Fail instead of falling back to polling when the queue is unavailable",
    )
    parser.set_defaults(fallback_to_polling=True)

    args = parser.parse_args()
    if args.max_wait_seconds < 0 or args.bot_recheck_seconds <= 0 or args.safety_recheck_seconds <= 0:
        parser.error("wait and recheck intervals must be valid positive/non-negative numbers")

    return watch_mr_events(args)


if __name__ == "__main__":
    sys.exit(main())
