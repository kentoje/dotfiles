#!/bin/bash
# Live read-only map. Close only the processes started by this scratch pane.
set -u
root=${ORCHESTRATOR_ROOT:-/Volumes/HomeX/kento/Documents/github/kentoje/orchestrator}
bin="$root/target/release/orchestrator"
export PATH="$PATH:/opt/homebrew/bin"

server=
observer=
cleanup() {
	"$(dirname "$0")/orchestrator-toggle.py" --forget
	local pid
	for pid in "$observer" "$server"; do
		[[ -n "$pid" ]] || continue
		kill "$pid" 2>/dev/null
		wait "$pid" 2>/dev/null
	done
}
trap cleanup EXIT
trap 'exit 1' HUP TERM INT

fail() {
	printf '\nOrchestrator — %s\nPress Enter to close.\n' "$1" >&2
	read -r _
	exit 1
}

wait_for_status() {
	local pid=$1 expected=$2 state i
	for ((i = 0; i < 50; i++)); do
		kill -0 "$pid" 2>/dev/null || return 1
		if state=$("$bin" status 2>/dev/null) && [[ "$state" == *"$expected" ]]; then
			return 0
		fi
		sleep 0.1
	done
	return 1
}

[[ -x "$bin" ]] || fail "Build the release binary in $root first."
command -v tuios >/dev/null || fail "TUIOS is missing from PATH."
printf 'Opening Orchestrator…\n'

# An existing service may have a supervised observer. Never replace its stream.
if ! "$bin" status >/dev/null 2>&1; then
	"$bin" serve &
	server=$!
	wait_for_status "$server" "" || fail "Local service did not start."
	"$bin" observe &
	observer=$!
	wait_for_status "$observer" " connected=1" || fail "No inventory received from TUIOS."
fi

"$bin" tui --local-panes --manifest "$root/themes/aoe2-de/theme.toml" --assets "$root/local/m0/assets" || fail "Unable to display the map."
