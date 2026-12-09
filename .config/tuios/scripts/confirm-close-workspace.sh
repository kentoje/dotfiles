#!/bin/sh
# Run from a tuios popup command. The popup lives on the workspace it opened
# over and appears in list-windows alongside the panes we're about to close.

session=${TUIOS_SESSION:?confirm-close-workspace: TUIOS_SESSION is not set}
popup_pane=${TUIOS_PANE_ID:?confirm-close-workspace: TUIOS_PANE_ID is not set}

windows=$(tuios list-windows -s "$session" --json) || exit 1
workspace=$(printf '%s\n' "$windows" | jq -er --arg popup "$popup_pane" \
	'.windows[] | select(.window_id == $popup) | .workspace') || exit 1

workspace_panes() {
	jq -ce --argjson workspace "$workspace" --arg popup "$popup_pane" \
		'[.windows[] | select(.workspace == $workspace and .window_id != $popup)]'
}

panes=$(printf '%s\n' "$windows" | workspace_panes) || exit 1
[ "$panes" != '[]' ] || exit 0

workspace_name=$(tuios list-workspaces -s "$session" --json |
	jq -r --argjson workspace "$workspace" \
		'.workspaces[] | select(.workspace == $workspace) | .name // "" | gsub("[[:cntrl:]]"; "")')
impact=$(printf '%s\n' "$panes" | jq -r '
	length as $panes |
	map(select((.agent_state // "none") != "none")) | length as $agents |
	"\($panes) \(if $panes == 1 then "pane" else "panes" end)" +
	if $agents == 0 then "" else " (\($agents) \(if $agents == 1 then "agent" else "agents" end))" end
') || exit 1

close_label="Close $impact"
choice=$(printf '%s\n' Cancel "$close_label" |
	FZF_DEFAULT_OPTS= FZF_DEFAULT_OPTS_FILE= fzf \
		--no-input --no-info --layout=reverse --margin=1,2 \
		--header="Close workspace $workspace${workspace_name:+ · $workspace_name}?" \
		--footer='hjkl or arrows  Move   Enter  Select   Esc  Cancel' \
		--bind='h:up,k:up,left:up,H:up,K:up,j:down,l:down,right:down,J:down,L:down') || exit 0
[ "$choice" = "$close_label" ] || exit 0

# If another client changed this workspace while the dialog was open, the
# displayed count is stale. Require a fresh confirmation for the new panes.
expected_ids=$(printf '%s\n' "$panes" | jq -c 'map(.window_id) | sort') || exit 1
windows=$(tuios list-windows -s "$session" --json) || exit 1
panes=$(printf '%s\n' "$windows" | workspace_panes) || exit 1
current_ids=$(printf '%s\n' "$panes" | jq -c 'map(.window_id) | sort') || exit 1
[ "$expected_ids" = "$current_ids" ] || exit 0

tuios close-workspace -s "$session" -- "$workspace" >/dev/null
