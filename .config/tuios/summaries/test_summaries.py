import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import summaries as s


def entry(role, text):
    return {"type": "message", "message": {"role": role, "content": [{"type": "text", "text": text}]}}


class Summaries(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        env = patch.multiple(s, HOME=home, STATE=home / "state", MODEL=home / "missing")
        env.start()
        self.addCleanup(env.stop)
        self.agent = dict(window_id="A", agent_session_id="session-01", harness_id="pi",
                          state="done", name="π - Check this - repo", completion_seq=7, cwd="/repo")
        self.path = home / ".pi/agent/sessions/repo/log_session-01.jsonl"
        self.path.parent.mkdir(parents=True)
        self.write({"type": "session_info", "name": "Check this"}, entry("user", "Check this"),
                   entry("assistant", "Fixed login."))

    def write(self, *entries):
        self.path.write_text("".join(json.dumps(e) + "\n" for e in entries))

    def test_title_and_private_history(self):
        db = s.database()
        self.addCleanup(db.close)
        with patch.object(s, "summarize", return_value=("Login", "Fixed login", "")) as model:
            s.update(db, self.agent)
            s.update(db, self.agent)
            model.assert_called_once()
        data = json.loads((s.STATE / "session-01.json").read_text())
        self.assertEqual((data["window"], data["seq"], data["automatic"]), ("A", 7, "Check this"))
        self.assertEqual(db.execute("select count(*) from turns").fetchone()[0], 1)
        self.agent["name"] = "π - Manual - repo"
        self.assertFalse(s.automatic_title(self.path, self.agent))

    def test_session_boundaries(self):
        for changes in (dict(state="working"), dict(source="program"), dict(state="needs_input"),
                        dict(agent_session_id="../other"), dict(harness_id="unknown")):
            self.assertIsNone(s.target({**self.agent, **changes}))

    def test_codex_uses_only_final_response(self):
        self.write(*[dict(type="response_item", payload=dict(type="message", role=role, phase=phase,
                         content=[dict(type="output_text", text=text)]))
                     for role, phase, text in [("user", None, "Check login"),
                                               ("assistant", "commentary", "working"),
                                               ("assistant", "final_answer", "Verified.")]])
        self.assertEqual(s.last_turn(self.path, "codex")[1:], ("Check login", "Verified."))

    def test_claude_and_omp_exclude_tool_payloads_and_new_requests(self):
        for harness in ("claude-code", "omp", "pi"):
            self.write(entry("user", "Run tests"), {"message": {"role": "user", "content": [
                {"type": "tool_result", "content": "private"}]}}, entry("assistant", "All passed"))
            self.assertEqual(s.last_turn(self.path, harness)[1:], ("Run tests", "All passed"))
            self.write(entry("assistant", "old"), entry("user", "new"))
            self.assertIsNone(s.last_turn(self.path, harness))

    def test_fallback_redaction_and_next(self):
        text = s.clean("token=abc123 \x1b[31mhttps://example.com/private\nNext step: Pick a browser.")
        self.assertNotIn("abc123", text)
        self.assertNotIn("example", text)
        self.assertNotIn("\x1b", text)
        self.assertEqual(s.summarize("task", text)[2], "Pick a browser")
        self.assertEqual(s.next_action("I ran the task."), "")
        self.assertEqual(s.summarize("task", "Done. Hold Cmd+E to try it."), ("", "Done.", ""))

    def test_explicit_follow_up_question(self):
        self.assertEqual(s.next_action("Tests passed. Should I commit the fix?"),
                         "Should I commit the fix?")

    def test_rebuild_without_repeating_inference(self):
        db = s.database()
        self.addCleanup(db.close)
        s.update(db, self.agent)
        path = s.STATE / "session-01.json"
        path.write_text("{")
        with patch.object(s, "summarize", side_effect=AssertionError):
            s.update(db, self.agent)
        self.assertEqual(json.loads(path.read_bytes())["outcome"], "Fixed login.")
