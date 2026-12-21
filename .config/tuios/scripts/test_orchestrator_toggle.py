"""Exercise routing without starting TUIOS or touching real panes."""
import importlib.util
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("toggle", Path(__file__).with_name("orchestrator-toggle.py"))
toggle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(toggle)


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.current = "one"
        self.owner = None
        self.active = "terminal"
        self.opened = 0
        mock = patch.object(toggle, "tui", self.call)
        mock.start()
        self.addCleanup(mock.stop)

    def call(self, cmd, *args):
        if cmd == "list-clients":
            return [{"pid": os.getppid(), "client_id": "c", "session": self.current}]
        if cmd == "ls":
            return [{"name": name, "id": name + "-id",
                     "windows": [{"scratch": True, "id": "map"}] if name == self.owner else []}
                    for name in ("one", "two")]
        if cmd == "list-windows":
            return {"current_workspace": 1, "focused_window_id": self.active,
                    "windows": [{"workspace": 1, "window_id": "terminal", "minimized": False}]}
        if cmd == "get-window":
            return {"scratch_name": toggle.KEY}
        if cmd == "call":
            self.assertEqual(args[0], "popup")
            self.opened += 1
            self.owner = self.current
            self.active = "map"
            return {"window_id": self.active}
        if cmd == "switch-session":
            self.assertEqual(args[:2], ("--client", "c"))
            self.current = args[-1]
        elif cmd == "focus-window":
            self.assertEqual(args[1], self.owner)
            self.active = args[-1]
        else:
            self.fail(cmd)

    def test_focus_resolves_the_full_size_scratch_definition(self):
        path = Path(__file__).parents[1] / "config.toml"
        commands = tomllib.loads(path.read_text())["keybindings"]["command"]
        spec, = [c for c in commands if c.get("name") == toggle.KEY]
        self.assertEqual((spec["type"], spec["width"], spec["height"]), ("scratch", "100%", "100%"))
        for key in ("prefix+j", "super+g"):
            binding, = [c for c in commands if c["key"] == key]
            self.assertEqual(binding["type"], "shell")
            self.assertIn("orchestrator-toggle.py", binding["command"])

    def test_hidden_map_survives_loss_of_route_and_returns_to_caller(self):
        route = toggle.toggle({})
        self.assertEqual(toggle.toggle(route), {})
        self.assertEqual(self.active, "terminal")
        self.current = "two"
        route = toggle.toggle({})
        self.assertEqual((self.current, self.active), ("one", "map"))
        toggle.toggle(route)
        self.assertEqual((self.current, self.active, self.opened), ("two", "terminal", 1))

    def test_quit_allows_new_owner_and_clears_only_its_own_route(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home):
            toggle.main()
            lock = Path(home) / ".cache/tuios/orchestrator.lock"
            with patch.object(toggle.sys, "argv", ["toggle", "--forget"]):
                with patch.dict(os.environ, TUIOS_PANE_ID="old"):
                    toggle.main()
                    self.assertTrue(lock.read_bytes())
                with patch.dict(os.environ, TUIOS_PANE_ID="map"):
                    toggle.main()
                    self.assertFalse(lock.read_bytes())
            self.owner, self.active, self.current = None, "terminal", "two"
            toggle.main()
            self.assertEqual((self.owner, self.opened), ("two", 2))


if __name__ == "__main__":
    unittest.main()
