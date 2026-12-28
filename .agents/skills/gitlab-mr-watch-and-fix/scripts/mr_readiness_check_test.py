"""Unit tests for the MR readiness verdict rules (fixtures shaped like GitLab API responses)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from typing import Any

from mr_readiness_check import evaluate_mr_readiness, exit_code_for_verdict

QODO = "service_account_group_8284447_d8d407ec69bdba6023f9557765ec3488"
SECURITY_GATE_BOT = "group_8284447_bot_5a645b147cafc8992d5950c48114c556"
AUTHOR = "kento.monthubert"
HEAD = "a" * 40
T0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)


def at(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def note(author: str, body: str, minutes: float, **extra: Any) -> dict[str, Any]:
    return {"author": {"username": author}, "body": body, "created_at": at(minutes), "system": False, **extra}


def system_note(body: str, minutes: float) -> dict[str, Any]:
    return {"author": {"username": AUTHOR}, "body": body, "created_at": at(minutes), "system": True}


def qodo_review(minutes: float, sha: str = HEAD, **extra: Any) -> dict[str, Any]:
    return note(
        QODO,
        "<h3>Code Review by Qodo</h3>\n<code>🐞 Bugs (0)</code>\n"
        f"<!-- https://gitlab.example/project/-/commit/{sha} -->",
        minutes,
        **extra,
    )


def bugbot_status(sha: str = HEAD, status: str = "success") -> dict[str, str]:
    return {"name": "Cursor Bugbot", "sha": sha, "status": status}


def thread(author: str, resolved: bool, minutes: float = 1) -> dict[str, Any]:
    return {
        "id": f"d-{author}-{minutes}",
        "notes": [note(author, "finding", minutes, resolvable=True, resolved=resolved)],
    }


def snapshot(
    draft: bool = False,
    pipeline_status: str = "success",
    pipeline_sha: str = HEAD,
    jobs: list[dict[str, Any]] | None = None,
    notes: list[dict[str, Any]] | None = None,
    discussions: list[dict[str, Any]] | None = None,
    parent_shas: list[str] | None = None,
    statuses: list[dict[str, str]] | None = None,
    head_minutes: float = 0,
    **mr_extra: Any,
) -> dict[str, Any]:
    return {
        "mr": {
            "iid": 1,
            "sha": HEAD,
            "draft": draft,
            "created_at": at(0),
            "author": {"username": AUTHOR},
            "head_pipeline": {"id": 9, "sha": pipeline_sha, "status": pipeline_status},
            **mr_extra,
        },
        "notes": notes if notes is not None else [qodo_review(3)],
        "head_version": {"head_commit_sha": HEAD, "created_at": at(head_minutes)},
        "head_commit_statuses": statuses if statuses is not None else [bugbot_status()],
        "discussions": discussions or [],
        "pipeline_jobs": jobs or [],
        "head_pipeline_parent_shas": parent_shas or [],
        "approvals": {"approvals_required": 2, "approvals_left": 2, "approved_by": []},
    }


def evaluate(
    snap: dict[str, Any],
    minutes_now: float = 30,
    review_timeout: int = 900,
    *,
    require_bugbot: bool = False,
) -> dict[str, Any]:
    return evaluate_mr_readiness(
        snap,
        T0 + timedelta(minutes=minutes_now),
        review_timeout,
        require_bugbot=require_bugbot,
    )


def action_names(result: dict[str, Any]) -> list[str]:
    return [action["action"] for action in result["actions"]]


class PipelineRulesTest(unittest.TestCase):
    def test_green_reviewed_mr_is_ready_for_human_review(self) -> None:
        result = evaluate(snapshot())
        self.assertEqual(result["verdict"], "ready_for_human_review")
        self.assertEqual(result["approvals"]["left"], 2)

    def test_pipeline_for_an_older_sha_is_pending(self) -> None:
        result = evaluate(snapshot(pipeline_sha="b" * 40))
        self.assertEqual(result["verdict"], "pending")
        self.assertFalse(result["pipeline_green"])

    def test_merged_results_pipeline_whose_parent_is_head_counts(self) -> None:
        result = evaluate(snapshot(pipeline_sha="c" * 40, parent_shas=["d" * 40, HEAD]))
        self.assertEqual(result["verdict"], "ready_for_human_review")

    def test_running_pipeline_is_pending(self) -> None:
        self.assertEqual(evaluate(snapshot(pipeline_status="running"))["verdict"], "pending")

    def test_failed_required_job_needs_a_fix(self) -> None:
        jobs = [
            {"name": "unit", "status": "failed", "allow_failure": False},
            {"name": "locale-drift", "status": "failed", "allow_failure": True},
        ]
        result = evaluate(snapshot(pipeline_status="failed", jobs=jobs))
        self.assertEqual(action_names(result), ["fix_failed_jobs"])
        self.assertEqual([job["name"] for job in result["actions"][0]["jobs"]], ["unit"])

    def test_failed_allow_failure_job_is_only_a_warning(self) -> None:
        jobs = [{"name": "locale-drift", "status": "failed", "allow_failure": True}]
        result = evaluate(snapshot(jobs=jobs))
        self.assertEqual(result["verdict"], "ready_for_human_review")
        self.assertIn("locale-drift", result["warnings"][0])

    def test_blocking_manual_job_is_a_blocker(self) -> None:
        jobs = [{"name": "approve-deploy", "status": "manual", "allow_failure": False}]
        result = evaluate(snapshot(pipeline_status="manual", jobs=jobs))
        self.assertEqual(action_names(result), ["report_blocker"])

    def test_manual_pipeline_with_only_optional_manual_jobs_is_green(self) -> None:
        jobs = [{"name": "build-staging", "status": "manual", "allow_failure": True}]
        self.assertTrue(evaluate(snapshot(pipeline_status="manual", jobs=jobs))["pipeline_green"])


class FeedbackRulesTest(unittest.TestCase):
    def test_unresolved_bot_thread_blocks(self) -> None:
        result = evaluate(snapshot(discussions=[thread(QODO, resolved=False)]))
        self.assertEqual(action_names(result), ["address_threads"])
        self.assertTrue(result["actions"][0]["threads"][0]["bot"])

    def test_declined_and_resolved_thread_does_not_block(self) -> None:
        declined = thread(QODO, resolved=True)
        declined["notes"].append(
            note(AUTHOR, "Not changing this one, because ...", 5, resolvable=True, resolved=True)
        )
        self.assertEqual(evaluate(snapshot(discussions=[declined]))["verdict"], "ready_for_human_review")

    def test_unanswered_human_comment_needs_a_reply(self) -> None:
        notes = [qodo_review(3), note(AUTHOR, "Fixed in abc", 4), note("reviewer.one", "Why this?", 6)]
        self.assertEqual(action_names(evaluate(snapshot(notes=notes))), ["reply_to_comments"])

    def test_review_command_is_not_a_comment_to_answer(self) -> None:
        notes = [note("reviewer.one", "/agentic_review", 2), qodo_review(3)]
        self.assertEqual(evaluate(snapshot(notes=notes))["verdict"], "ready_for_human_review")

    def test_operator_drives_a_bot_opened_mr(self) -> None:
        notes = [qodo_review(3), note("renovate.bot.like", "update", 1), note("kento", "/agentic_review", 2), note("kento", "Rebased and fixed e2e", 4)]
        snap = snapshot(notes=notes, author={"username": "renovate.bot.like"})
        self.assertEqual(evaluate({**snap, "operator": "kento"})["verdict"], "ready_for_human_review")
        self.assertEqual(action_names(evaluate(snap)), ["reply_to_comments"], "Without the operator, its notes look like another human's.")

    def test_reviewer_comment_after_the_operator_still_needs_a_reply(self) -> None:
        notes = [qodo_review(3), note("kento", "Rebased", 4), note("reviewer.one", "Why this?", 6)]
        snap = snapshot(notes=notes, author={"username": "renovate.bot.like"})
        self.assertEqual(action_names(evaluate({**snap, "operator": "kento"})), ["reply_to_comments"])

    def test_answered_human_comment_does_not_block(self) -> None:
        notes = [qodo_review(3), note("reviewer.one", "Why this?", 6), note(AUTHOR, "Because ...", 7)]
        self.assertEqual(evaluate(snapshot(notes=notes))["verdict"], "ready_for_human_review")

    def test_failed_security_gate_blocks(self) -> None:
        notes = [qodo_review(3), note(SECURITY_GATE_BOT, "# Security Gate FAILED\n...", 5)]
        self.assertEqual(action_names(evaluate(snapshot(notes=notes))), ["fix_security_gate"])

    def test_newer_passed_security_gate_wins(self) -> None:
        notes = [
            qodo_review(3),
            note(SECURITY_GATE_BOT, "# Security Gate FAILED\n...", 5),
            note(SECURITY_GATE_BOT, "# Security Gate PASSED\n...", 9),
        ]
        self.assertEqual(evaluate(snapshot(notes=notes))["security_gate"], "PASSED")

    def test_unanswered_human_thread_needs_the_agent(self) -> None:
        result = evaluate(snapshot(discussions=[thread("reviewer.one", resolved=False)]))
        self.assertEqual(action_names(result), ["address_threads"])

    def test_answered_human_thread_waits_on_the_reviewer(self) -> None:
        answered = thread("reviewer.one", resolved=False)
        answered["notes"].append(note(AUTHOR, "Fixed in abc", 5, resolvable=True, resolved=False))
        result = evaluate(snapshot(discussions=[answered]))
        self.assertEqual(result["verdict"], "ready_for_human_review")
        self.assertEqual(len(result["awaiting_reviewer"]), 1)

    def test_answered_bot_thread_still_needs_resolving(self) -> None:
        answered = thread(QODO, resolved=False)
        answered["notes"].append(note(AUTHOR, "Fixed in abc", 5, resolvable=True, resolved=False))
        self.assertEqual(action_names(evaluate(snapshot(discussions=[answered]))), ["address_threads"])

    def test_conflicts_trigger_rebase_branch(self) -> None:
        result = evaluate(snapshot(has_conflicts=True))
        self.assertEqual(action_names(result), ["rebase_branch"])
        self.assertIn("--force-with-lease", result["actions"][0]["reason"])


class AutomatedReviewRulesTest(unittest.TestCase):
    def test_clean_draft_is_preserved_even_if_review_never_runs(self) -> None:
        result = evaluate(snapshot(draft=True, notes=[], statuses=[]))
        self.assertEqual(result["verdict"], "draft_preserved")
        self.assertEqual(exit_code_for_verdict(result["verdict"]), 30)
        self.assertEqual(action_names(result), [])
        self.assertEqual(result["automated_reviews"], {})

    def test_draft_still_checks_the_pipeline_and_threads(self) -> None:
        result = evaluate(snapshot(draft=True, pipeline_status="failed", discussions=[thread(QODO, False)]))
        self.assertEqual(action_names(result), ["fix_failed_jobs", "address_threads"])

    def test_ready_waits_for_both_bots_on_the_current_head_when_bugbot_required(self) -> None:
        result = evaluate(snapshot(notes=[qodo_review(3)], statuses=[]), minutes_now=5, require_bugbot=True)
        self.assertEqual(result["verdict"], "pending")
        self.assertEqual(result["automated_reviews"]["bugbot"]["state"], "waiting")

    def test_stale_reviews_do_not_count_even_if_the_qodo_note_was_edited(self) -> None:
        old_sha = "b" * 40
        result = evaluate(
            snapshot(notes=[qodo_review(3, old_sha, updated_at=at(9))],
                     statuses=[bugbot_status(old_sha)], head_minutes=8),
            minutes_now=10,
            require_bugbot=True,
        )
        self.assertEqual(result["verdict"], "pending")
        self.assertEqual(len(result["waiting_on"]), 2)

    def test_qodo_in_place_review_update_can_confirm_the_new_head(self) -> None:
        result = evaluate(snapshot(notes=[qodo_review(3, updated_at=at(9))], head_minutes=8))
        self.assertEqual(result["verdict"], "ready_for_human_review")

    def test_qodo_summary_and_busy_placeholder_do_not_confirm_a_review(self) -> None:
        link = f"<!-- https://gitlab.example/project/-/commit/{HEAD} -->"
        notes = [
            note(QODO, f"<h3>PR Summary by Qodo</h3>\n{link}", 3),
            note(QODO, f"<h3>Qodo is busy working</h3>\n{link}", 4),
            note(QODO, '<img alt="Remediation recommended">', 5),
        ]
        result = evaluate(snapshot(notes=notes), minutes_now=6)
        self.assertEqual(result["automated_reviews"]["qodo"]["state"], "waiting")

    def test_qodo_does_not_count_a_head_sha_appearing_only_in_review_history(self) -> None:
        old_review = qodo_review(3, "b" * 40)
        old_review["body"] += (
            "\n<!-- qodo-previous-reviews:start -->\n"
            + qodo_review(2)["body"]
            + "\n<!-- qodo-previous-reviews:end -->"
        )
        result = evaluate(snapshot(notes=[old_review]), minutes_now=6)
        self.assertEqual(result["automated_reviews"]["qodo"]["state"], "waiting")

    def test_bugbot_findings_or_failed_status_alone_do_not_confirm_completion(self) -> None:
        notes = [qodo_review(3), note("project_1_bot_a", "<!-- BUGBOT_REVIEW -->", 4)]
        statuses = [bugbot_status(status="failed"), bugbot_status()]
        result = evaluate(snapshot(notes=notes, statuses=statuses), minutes_now=6, require_bugbot=True)
        self.assertEqual(result["automated_reviews"]["bugbot"]["state"], "waiting")

    def test_missing_automatic_reviews_request_each_bot_after_grace_period(self) -> None:
        result = evaluate(snapshot(notes=[], statuses=[]), require_bugbot=True)
        self.assertEqual(action_names(result), ["request_qodo_review", "request_bugbot_review"])
        self.assertTrue(all(action["head_sha"] == HEAD for action in result["actions"]))

    def test_automatic_window_restarts_when_a_draft_is_marked_ready(self) -> None:
        notes = [system_note("marked this merge request as **ready**", 29)]
        result = evaluate(snapshot(notes=notes, statuses=[]))
        self.assertEqual(result["verdict"], "pending")

    def test_stale_manual_request_is_not_reused_for_a_new_head(self) -> None:
        notes = [note(AUTHOR, "/agentic_review", 2), note(AUTHOR, "bugbot run", 2)]
        result = evaluate(snapshot(notes=notes, statuses=[], head_minutes=8), require_bugbot=True)
        self.assertEqual(action_names(result), ["request_qodo_review", "request_bugbot_review"])

    def test_manual_requests_time_out_as_blockers(self) -> None:
        notes = [note("reviewer.one", "/agentic_review", 16), note("reviewer.one", "bugbot run", 16)]
        snap = snapshot(notes=notes, statuses=[])
        self.assertEqual(evaluate(snap, minutes_now=17, require_bugbot=True)["verdict"], "pending")
        result = evaluate(snap, minutes_now=32, require_bugbot=True)
        self.assertEqual(action_names(result), ["report_blocker", "report_blocker"])
        self.assertIn("Qodo", result["actions"][0]["reason"])
        self.assertIn("Bugbot", result["actions"][1]["reason"])

    def test_waits_for_gitlab_to_publish_the_new_diff_version(self) -> None:
        snap = {**snapshot(notes=[], statuses=[]), "head_version": None}
        self.assertEqual(evaluate(snap)["verdict"], "pending")

    def test_default_skips_missing_bugbot_status_but_still_requires_qodo(self) -> None:
        snap = snapshot(statuses=[])
        result = evaluate(snap)
        self.assertEqual(result["verdict"], "ready_for_human_review")
        self.assertNotIn("bugbot", result["automated_reviews"])
        no_qodo = snapshot(notes=[], statuses=[])
        result_no_qodo = evaluate(no_qodo)
        self.assertEqual(action_names(result_no_qodo), ["request_qodo_review"])

    def test_merged_and_closed_mrs_exit_immediately(self) -> None:
        for state in ("merged", "closed"):
            snap = snapshot(notes=[], statuses=[], pipeline_status="running")
            snap["mr"]["state"] = state
            result = evaluate(snap)
            self.assertEqual(result["verdict"], state)
            self.assertEqual(exit_code_for_verdict(result["verdict"]), 0)
            self.assertEqual(result["actions"], [])
            self.assertEqual(result["waiting_on"], [])


if __name__ == "__main__":
    unittest.main()
