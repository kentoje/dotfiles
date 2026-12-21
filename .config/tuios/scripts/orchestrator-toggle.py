#!/usr/bin/env python3
"""Show the same Orchestrator scratch pane from any session on this TUIOS server."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

NAME = "Orchestrator map"
KEY = "orchestrator-map"
LAUNCHER = Path(__file__).with_name("orchestrator.sh")


def tui(*args):
    binary = os.environ.get("TUIOS_BIN", "tuios")
    return json.loads(subprocess.check_output([binary, *args], timeout=5))


def find_map(sessions):
    # The all-panes index excludes scratches. Resolve them by ID, even after a rename.
    for session in sessions:
        for window in session.get("windows") or []:
            if window.get("scratch"):
                pane = tui("get-window", "-s", session["name"], "--json", "--", window["id"])
                if pane.get("scratch_name") == KEY or pane.get("custom_name") == NAME:
                    return session, window["id"]
    return None, None


def switch(client, session):
    tui("switch-session", "--client", client, "--json", "--", session)


def focus(session, window):
    tui("focus-window", "-s", session, "--json", "--", window)


def toggle(previous):
    clients = [c for c in tui("list-clients", "--json") if c["session"]]
    caller = next((c for c in clients if c["pid"] == os.getppid()), None)
    if not caller:
        matches = [c for c in clients if c["session"] == os.environ["TUIOS_SESSION"]]
        if len(matches) != 1:
            raise RuntimeError("Cannot identify the invoking TUIOS client")
        caller = matches[0]
    client, current = caller["client_id"], caller["session"]
    sessions = tui("ls", "--json")
    owner, window = find_map(sessions)
    name = owner["name"] if owner else current
    layout = tui("list-windows", "-s", name, "--json")
    active = layout["focused_window_id"]
    if window and window == active and name == current:
        # Focusing a regular pane hides the scratch without stopping its process.
        normal = [p["window_id"] for p in layout["windows"]
                  if not p.get("scratch") and not p["minimized"]
                  and p["workspace"] == layout["current_workspace"]]
        back = previous.get("back")
        if normal:
            focus(name, back if back in normal else normal[0])
        if previous.get("client") == client and previous.get("window") == window:
            target = next((s for s in sessions if s["id"] == previous["origin"]), None)
            if target and target["name"] != current:
                switch(client, target["name"])
        return {}

    origin = next(s["id"] for s in sessions if s["name"] == current)
    back = previous.get("back") if active == window else active
    if not window:
        window = tui("call", "popup", json.dumps({
            "session": current, "scratch": True, "scratch_name": KEY,
            "name": NAME, "command": [str(LAUNCHER)], "width": "100%", "height": "100%",
        }))["window_id"]
    else:
        if current != name:
            switch(client, name)
        focus(name, window)
    return dict(client=client, origin=origin, back=back, window=window)


def main():
    directory = Path.home() / ".cache/tuios"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Serialize discovery + creation across clients. Only the return address is
    # temporary, never trust it to decide whether a map exists.
    fd = os.open(directory / "orchestrator.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            previous = json.load(lock)
        except ValueError:
            previous = {}
        if sys.argv[1:] == ["--forget"]:
            if previous.get("window") != os.getenv("TUIOS_PANE_ID"):
                return
            route = {}
        else:
            route = toggle(previous)
        lock.seek(0)
        lock.truncate()
        if route:
            json.dump(route, lock)


if __name__ == "__main__":
    main()
