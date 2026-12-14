#!/bin/sh
# Install or undo the trial without restarting TuiOS or touching agent hooks.
set -eu
cd "$(dirname "$0")"
bin="$HOME/.local/bin"
state="$HOME/.local/state/tuios-summaries"
label=local.tuios.turn-summaries
domain="gui/$(id -u)"
plist="$HOME/Library/LaunchAgents/$label.plist"
rail="$bin/tuios-agent-rail"
backup="$state/rail-before-summaries"

stop_worker() {
    if launchctl print "$domain/$label" >/dev/null 2>&1; then
        launchctl bootout "$domain/$label"
    fi
}

if [ "${1:-}" = --undo ]; then
    test -f "$backup"
    stop_worker
    if [ -f "$plist" ]; then mv "$plist" "$state/disabled.plist"; fi
    install -m 755 "$backup" "$rail.new"
    mv "$rail.new" "$rail"
    echo "Restored the original rail. Local history remains in $state."
    exit 0
fi

repo="${1:-$HOME/Documents/github/kentoje/tuios-agent-rail}"
test -f "$repo/Cargo.toml"
mkdir -p "$bin" "$HOME/Library/LaunchAgents"
mkdir -p -m 700 "$state"
if [ ! -f "$backup" ]; then install -m 755 "$rail" "$backup"; fi
cargo build --manifest-path "$repo/Cargo.toml" --locked --release
swiftc -parse-as-library -O Summarize.swift -o "$bin/tuios-summarize.new"
stop_worker
mv "$bin/tuios-summarize.new" "$bin/tuios-summarize"
install -m 755 summaries.py "$bin/tuios-summaries"
install -m 755 "$repo/target/release/tuios-agent-rail" "$rail.new"
mv "$rail.new" "$rail"
/usr/bin/python3 - "$plist" "$label" "$bin/tuios-summaries" <<'PY'
import os, plistlib, sys
_, path, label, worker = sys.argv
socket = f"/tmp/tuios-{os.getuid()}/tuios.sock"
with open(path, "wb") as file:
    plistlib.dump(dict(Label=label, ProgramArguments=["/usr/bin/python3", worker, "--watch"],
                       KeepAlive={"PathState": {socket: True}}, ThrottleInterval=20,
                       ProcessType="Background"), file)
PY
launchctl bootstrap "$domain" "$plist"
