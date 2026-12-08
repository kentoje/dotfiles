---
name: tuios-close-workspace
description: Close the tuios workspace containing the calling agent. Use when the user asks the agent to kill or close its own tuios workspace or tab.
---

# Close your tuios workspace

`tuios close-workspace` closes every regular pane in the workspace, including your own. Use it when the user has authorized closing the whole workspace. It requires the tuios `admin` grant.

1. Run `tuios whoami --json`. Confirm that `in_pane` is true and `grants` contains `admin`. Take the target from `session` and `workspace`. The latter is your pane's workspace. The `current_workspace` field follows the user's focus.
2. Set `session` and `workspace` to those values in your shell and inspect the panes that will close:

   ```sh
   tuios list-windows -s "$session" --json |
     jq --argjson workspace "$workspace" '
       .windows[] | select(.workspace == $workspace) |
       {window_id, display_name, title, agent_state}'
   ```

   Check for running work and confirm with the user if any pane falls outside the authorized closure.
3. Finish any requested work and report the result before closing. If the workspace layout changed or you paused for input, resolve the target and check its panes again because workspace numbers can shift.
4. As your last action, pass both targets explicitly:

   ```sh
   tuios close-workspace -s "$session" "$workspace"
   ```

   Omitting the workspace number closes the workspace in focus. If tuios returns `forbidden`, stop and report that the pane lacks permission. If the command is interrupted, check the original pane IDs from outside the target workspace before retrying.
