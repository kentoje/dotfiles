#!/usr/bin/python3
"""Read settled, local coding turns and cache private summaries for the rail."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time
import unicodedata

HOME = Path.home()
STATE = HOME / ".local/state/tuios-summaries"
MODEL = HOME / ".local/bin/tuios-summarize"
TUIOS = os.environ.get("TUIOS_BIN", "/opt/homebrew/bin/tuios")
PATTERNS = {
    "pi": ".pi/agent/sessions/*/*_{}.jsonl",
    "omp": ".omp/agent/sessions/*/*_{}.jsonl",
    "codex": ".codex/sessions/*/*/*/*-{}.jsonl",
    "claude-code": ".claude/projects/*/{}.jsonl",
}
MASK = re.compile(
    r"(?i)https?://\S+|[\w.+-]+@[\w.-]+\.\w+|(?:password|secret|token|api[_-]?key|authorization)"
    r"""["']?\s*[:=]\s*["']?[^\s,]+|bearer\s+\S+|\b\d{10,}\b|[\w+/=-]{28,}"""
)


def clean(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = " ".join(text.split())
    text = "".join(c for c in text if unicodedata.category(c)[0] != "C")
    return MASK.sub("[redacted]", text)


def clip(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit-1].rsplit(" ", 1)[0].rstrip(".,") + "…"


def message(entry, harness):
    """Only user text and answers. Ignore reasoning, tools, system prompts and commentary."""
    if not isinstance(entry, dict):
        return None
    if harness == "codex":
        msg = entry.get("payload", {})
        if entry.get("type") != "response_item" or not isinstance(msg, dict) or msg.get("type") != "message":
            return None
        if msg.get("phase") not in (None, "final_answer"):
            return None
    else:
        if entry.get("isSidechain") or entry.get("isMeta"):
            return None
        msg = entry.get("message", {})
    if not isinstance(msg, dict) or msg.get("role") not in ("assistant", "user"):
        return None
    content = msg.get("content", "")
    if isinstance(content, list):
        if any(b.get("type") in ("tool_use", "toolCall") for b in content):
            return None
        content = " ".join(b.get("text", "") for b in content
                           if b.get("type") in ("text", "input_text", "output_text"))
    if not isinstance(content, str) or not content or content.startswith(("# AGENTS.md", "<environment_context>", "<turn_aborted>")):
        return None
    if content.startswith("<skill "):
        content = content.split("</skill>")[-1].strip()
    if msg.get("stopReason") in ("error", "aborted", "toolUse"):
        return None
    return msg["role"], content


def last_turn(path, harness):
    # Read a bounded tail, even for long sessions containing embedded media.
    with path.open("rb") as stream:
        start = max(0, stream.seek(0, 2) - 8 * 1024 * 1024)
        stream.seek(start)
        if start:
            stream.readline()
        lines = stream.readlines()
    answer = request = key = ""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        part = message(entry, harness)
        if not part:
            continue
        role, text = part
        if role == "user":
            request = text
            break
        if not answer:
            answer = text
            key = hashlib.sha256(line).hexdigest()
    if not answer:
        return None
    if len(answer) > 2800:
        answer = answer[:2200] + " … " + answer[-600:]
    return key, clean(request[:1000]), clean(answer)


def automatic_title(path, agent):
    # Pi's title extension names sessions from the beginning of the first prompt.
    # Never rename the actual pane or override a subsequently edited session name.
    if agent["harness_id"] != "pi":
        return ""
    folder = Path(agent["cwd"]).name
    with path.open("rb") as stream:
        name = ""
        for line in stream:
            if stream.tell() > 8 * 1024 * 1024:
                break
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") == "session_info":
                name = entry.get("name", "")
                if not name or len(name) > 40 or len(name.split()) > 6:
                    break
                if agent["name"] != f"π - {name} - {folder}":
                    break
            part = message(entry, "pi")
            if name and part and part[0] == "user":
                return name if part[1].strip().casefold().startswith(name.casefold()) else ""
    return ""


def next_action(answer):
    # Only surface explicit handoffs and closing questions, never inferred requests.
    match = re.search(r"(?i)\b(?:next step|next action|action required|blocked on)\s*:\s*([^.!?]{8,150})", answer)
    if match:
        return match[1].strip("* ")
    question = re.search(r"(?i)\b((?:would you|do you|should I|can you|could you|which|shall I) [^?.!]{4,140}\?)$", answer)
    if question:
        return question[1]
    return ""


def summarize(request, answer):
    # Remove optional shortcut tips before either the model or the excerpt sees them.
    answer = re.sub(r"(?i)\b(?:hold|press) (?:cmd|command|ctrl|control|alt|option)\+\S+ to try (?:it|this|it out)[.!]?", "", answer).strip()
    if not answer:
        return "", "", ""
    try:
        result = subprocess.run([MODEL], input=json.dumps(dict(request=request, answer=answer)),
                                capture_output=True, text=True, check=True, timeout=25)
        data = json.loads(result.stdout)
        task, outcome = [clean(data[k]).strip("* ") for k in ("task", "outcome")]
        action = next_action(answer)
        outcome = re.sub(r" in \x60?\[redacted\](?:\.\w+)?\x60?", "", outcome)
        outcome = outcome.replace("\x60", "")
        if task and outcome:
            task = task[0].upper() + task[1:]
            return clip(task, 40), clip(outcome, 80), clip(action, 80)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
    # Keep a short excerpt when Apple Intelligence is offline. Never infer an action.
    return "", clip(answer.strip("*# "), 80), clip(next_action(answer), 80)


def roster():
    result = subprocess.check_output([TUIOS, "list-agents", "--all-sessions", "--json"], timeout=5)
    return {a["window_id"]: a for a in json.loads(result)["agents"]}


def target(agent):
    harness = agent.get("harness_id")
    harness = {"claude": "claude-code", "oh-my-pi": "omp"}.get(harness, harness)
    sid = agent.get("agent_session_id") or ""
    if (harness not in PATTERNS or agent.get("source") == "program"
            or agent.get("state") not in ("done", "idle")
            or not re.fullmatch(r"[a-zA-Z0-9_-]{8,64}", sid)):
        return None
    return harness, sid, agent.get("completion_seq", 0)


def database():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(STATE / "history.sqlite")
    db.execute("""CREATE TABLE IF NOT EXISTS turns (
        harness TEXT, sid TEXT, digest TEXT, project TEXT, saved INTEGER,
        task TEXT, outcome TEXT, action TEXT, PRIMARY KEY(harness,sid,digest))""")
    return db


def update(db, agent):
    identity = target(agent)
    if not identity:
        return
    harness, sid, seq = identity
    path = next(HOME.glob(PATTERNS[harness].format(sid)), None)
    if not path or path.is_symlink() or not path.is_file():
        return
    turn = last_turn(path, harness)
    if not turn:
        return
    digest, request, answer = turn
    row = db.execute("SELECT task,outcome,action FROM turns WHERE harness=? AND sid=? AND digest=?",
                     (harness, sid, digest)).fetchone()
    if row is None:
        row = summarize(request, answer)
        if not row[1]:
            return
        with db:
            db.execute("INSERT OR IGNORE INTO turns VALUES (?,?,?,?,?,?,?,?)",
                       (harness, sid, digest, clean(Path(agent["cwd"]).name), int(time.time()), *row))
    task, outcome, action = row
    data = dict(window=agent["window_id"], seq=seq, task=task, outcome=outcome,
                next=action, automatic=automatic_title(path, agent))
    dest = STATE / f"{sid}.json"
    encoded = json.dumps(data).encode()
    if dest.exists() and dest.read_bytes() == encoded:
        return
    with tempfile.NamedTemporaryFile(dir=STATE, delete=False) as tmp:
        tmp.write(encoded)
    os.replace(tmp.name, dest)


def sync(db, window=None):
    for pane, agent in roster().items():
        if window and window != pane:
            continue
        try:
            update(db, agent)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError, sqlite3.Error) as error:
            print("Summary skipped:", pane, type(error).__name__, flush=True)


def watch(db):
    # Subscribe before the first snapshot. Reconcile on gaps and quiet reconnects.
    while True:
        with subprocess.Popen([TUIOS, "subscribe", "--types", "agent-state",
                               "--timeout", "180000"], stdout=subprocess.PIPE) as events:
            try:
                for line in events.stdout:
                    event = json.loads(line)
                    if event["type"] in ("subscribed", "gap"):
                        sync(db)
                    elif event.get("state") in (None, "done", "idle"):
                        sync(db, event.get("window"))
            finally:
                if events.poll() is None:
                    events.terminate()
        if events.returncode:
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--watch", action="store_true")
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--search", metavar="TEXT")
    args = parser.parse_args()
    os.umask(0o077)
    db = database()
    if args.watch:
        watch(db)
    elif args.once:
        sync(db)
    else:
        for record in db.execute("""SELECT datetime(saved,'unixepoch','localtime'), project,
                harness, task, outcome, action, sid FROM turns ORDER BY saved DESC"""):
            if args.search.casefold() in " ".join(record).casefold():
                print(" · ".join(filter(None, record)))


if __name__ == "__main__":
    main()
