"""Unit tests for mr_watch_events.py."""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import mr_watch_events


class MrWatchEventsTests(unittest.TestCase):
    def test_queue_name_for_mr_is_valid_and_scoped(self) -> None:
        name = mr_watch_events.queue_name_for_mr("example-org/group/app-a", "72")
        self.assertEqual(name, "gitlab-mr-watch-example-org-group-app-a-mr-72")
        self.assertLessEqual(len(name), 80)

    def test_exclusive_mr_lock_blocks_second_watcher(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_dir = Path(tmp)
            with mr_watch_events.acquire_mr_lock(lock_dir, "example-org/group/app-a", "72"):
                with self.assertRaises(RuntimeError):
                    with mr_watch_events.acquire_mr_lock(lock_dir, "example-org/group/app-a", "72"):
                        pass
            # Released cleanly after context exit
            with mr_watch_events.acquire_mr_lock(lock_dir, "example-org/group/app-a", "72"):
                pass

    def test_deduplicates_events_by_uuid(self) -> None:
        fake_messages = {
            "Messages": [
                {
                    "MessageId": "m1",
                    "ReceiptHandle": "r1",
                    "Body": json.dumps({"event_uuid": "dup-1", "event_type": "Pipeline Hook", "action": "running"}),
                },
                {
                    "MessageId": "m2",
                    "ReceiptHandle": "r2",
                    "Body": json.dumps({"event_uuid": "dup-1", "event_type": "Pipeline Hook", "action": "running"}),
                },
                {
                    "MessageId": "m3",
                    "ReceiptHandle": "r3",
                    "Body": json.dumps({"event_uuid": "new-2", "event_type": "Pipeline Hook", "action": "success"}),
                },
            ]
        }
        seen: set[str] = set()
        with patch.object(mr_watch_events, "aws_json", side_effect=[fake_messages, {}, {}, {}]):
            events = mr_watch_events.receive_and_drain_events(
                queue_url="https://sqs.example/q",
                wait_seconds=1,
                seen_uuids=seen,
                region="us-west-2",
                profile=None,
            )
        self.assertEqual(len(events), 2)
        self.assertEqual([e["event_uuid"] for e in events], ["dup-1", "new-2"])

    def test_falls_back_to_polling_when_queue_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            checker = Path(tmp) / "fake_checker.py"
            checker.write_text("#!/usr/bin/env python3\n")
            args = argparse.Namespace(
                project="example-org/group/app-a",
                iid="72",
                max_wait_seconds=10,
                automated_review_timeout_seconds=900,
                bot_recheck_seconds=2,
                safety_recheck_seconds=5,
                poll_interval_seconds=1,
                sns_topic_arn="arn:aws:sns:us-west-2:123:topic",
                queue_url=None,
                aws_region="us-west-2",
                aws_profile="",
                checker_path=str(checker),
                lock_dir=tmp,
                no_lock=False,
                fallback_to_polling=True,
            )
            pending = (20, {"verdict": "pending", "mr": {"source_branch": "feat/x"}, "waiting_on": ["ci"]})
            ready = (0, {"verdict": "ready_for_human_review", "mr": {"source_branch": "feat/x"}, "waiting_on": []})
            buf = io.StringIO()
            with patch.object(mr_watch_events, "run_shared_checker", side_effect=[pending, ready]), patch.object(
                mr_watch_events,
                "ensure_mr_queue_subscription",
                side_effect=subprocess.CalledProcessError(1, "aws"),
            ), patch.object(mr_watch_events.time, "sleep"):
                with redirect_stdout(buf):
                    code = mr_watch_events.watch_mr_events(args)
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["verdict"], "ready_for_human_review")
            self.assertTrue(payload["watcher"]["fallback_used"])
            self.assertEqual(payload["watcher"]["mode"], "polling_fallback")

    def test_wakes_on_queue_event_and_rechecks_live_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            checker = Path(tmp) / "fake_checker.py"
            checker.write_text("#!/usr/bin/env python3\n")
            args = argparse.Namespace(
                project="example-org/group/app-a",
                iid="72",
                max_wait_seconds=10,
                automated_review_timeout_seconds=900,
                bot_recheck_seconds=2,
                safety_recheck_seconds=5,
                poll_interval_seconds=1,
                sns_topic_arn="arn:aws:sns:us-west-2:123:topic",
                queue_url="https://sqs.example/mr-72",
                aws_region="us-west-2",
                aws_profile="",
                checker_path=str(checker),
                lock_dir=tmp,
                no_lock=False,
                fallback_to_polling=True,
            )
            pending = (20, {"verdict": "pending", "mr": {"source_branch": "feat/x"}, "waiting_on": ["ci"]})
            action = (10, {"verdict": "action_required", "mr": {"source_branch": "feat/x"}, "actions": [{"action": "fix_failed_jobs"}]})
            buf = io.StringIO()
            with patch.object(mr_watch_events, "run_shared_checker", side_effect=[pending, action]), patch.object(
                mr_watch_events,
                "receive_and_drain_events",
                return_value=[{"event_uuid": "e1", "event_type": "Pipeline Hook", "action": "failed"}],
            ):
                with redirect_stdout(buf):
                    code = mr_watch_events.watch_mr_events(args)
            self.assertEqual(code, 10)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["verdict"], "action_required")
            self.assertEqual(payload["watcher"]["events_received"], 1)
            self.assertEqual(payload["watcher"]["last_wake_reason"], "event:Pipeline Hook")

    def test_falls_back_to_polling_when_sns_topic_arn_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            checker = Path(tmp) / "fake_checker.py"
            checker.write_text("#!/usr/bin/env python3\n")
            args = argparse.Namespace(
                project="example-org/group/app-a",
                iid="72",
                max_wait_seconds=10,
                automated_review_timeout_seconds=900,
                bot_recheck_seconds=2,
                safety_recheck_seconds=5,
                poll_interval_seconds=1,
                sns_topic_arn="",
                queue_url=None,
                aws_region="us-west-2",
                aws_profile="",
                checker_path=str(checker),
                lock_dir=tmp,
                no_lock=False,
                fallback_to_polling=True,
            )
            pending = (20, {"verdict": "pending", "mr": {"source_branch": "feat/x"}, "waiting_on": ["ci"]})
            ready = (0, {"verdict": "ready_for_human_review", "mr": {"source_branch": "feat/x"}, "waiting_on": []})
            buf = io.StringIO()
            with patch.object(mr_watch_events, "run_shared_checker", side_effect=[pending, ready]), patch.object(
                mr_watch_events.time, "sleep"
            ):
                with redirect_stdout(buf):
                    code = mr_watch_events.watch_mr_events(args)
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["watcher"]["fallback_used"])
            self.assertIn("GITLAB_MR_WATCH_SNS_TOPIC_ARN", payload["watcher"]["fallback_reason"])


if __name__ == "__main__":
    unittest.main()
