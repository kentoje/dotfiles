# TuiOS turn summaries

Hold Cmd+E to see the last outcome and, when available, an explicit next step,
blocker or closing question from the answer.
A dot marks TuiOS's unread completions. Manual pane names take priority.
The rail can replace Pi's automatic first-prompt label for display only.
Short terminals keep the selected card's details and omit extra grid lines first.

## Local trial

Run `~/.config/tuios/summaries/install.sh` to build both components and install
the per-user macOS LaunchAgent. The default rail checkout is
`~/Documents/github/kentoje/tuios-agent-rail`. Pass another checkout as the first
argument if needed. Requires Cargo, the macOS Swift SDK with Foundation Models,
Python 3 and Homebrew TuiOS at `/opt/homebrew/bin/tuios`.

- `tuios-summaries --search watcher` searches saved results, including closed conversations.
- `tuios-summaries --once` refreshes current settled conversations manually.
- `launchctl print gui/$(id -u)/local.tuios.turn-summaries` shows worker status.
- `~/.config/tuios/summaries/install.sh --undo` stops the worker, disables startup
  and restores the pre-trial rail. It leaves local history and the two helper
  executables in place.
- Run `/usr/bin/python3 -B -m unittest -v` here to test the transcript readers.

## Data flow

The worker subscribes to local agent state changes and reconciles every three
minutes. It reads the most recent settled answer from standard local Pi, OMP,
Claude Code and Codex session files, using the conversation ID from TuiOS.
It skips remote reports and incomplete turns. Fast consecutive turns can
coalesce. History starts with the latest answer in each open conversation.
It is a record of observed results, not a complete transcript.

Apple's on-device model receives a bounded request and answer after best-effort
masking. An unavailable model falls back to a short excerpt. Summaries can
contain mistakes or sensitive details. They are display text only. No
commands, approvals or messages are generated from them.

The private directory `~/.local/state/tuios-summaries` holds SQLite history,
per-conversation JSON snapshots and the rail backup. No raw transcripts are
copied there. The rail checks the pane, conversation and completion number
before displaying a snapshot. It never waits for the model. The two-line rail
continues to work without a worker or when a matching snapshot is missing.
