---
name: tuios-close-workspace
description: Remove the entire tuios session containing the calling agent. Use when the user invokes tuios-close-workspace or asks the agent to close or kill its own tuios session.
---

# Close your tuios session

This skill removes the calling agent's session from the session list. `tuios kill-session` closes every pane across all workspaces in that session and disconnects its attached clients. An explicit request to run this skill or close the entire session authorizes that scope. If the user asks to close only a numbered workspace or a single pane, honor that narrower scope.

1. Run `tuios whoami --json`. Confirm that `in_pane` is true and `grants` contains `admin`. Set `session` to the live `session` field. The initial environment can contain an old name after a session rename. If the command cannot identify your pane, stop and report that you could not verify the session and grants.
2. Inspect every pane in the session before closing it:

   ```sh
   tuios list-windows -s "$session" --json |
     jq '.windows[] | {workspace, window_id, display_name, title, agent_state}'
   ```

   Check for running work and confirm with the user if any pane falls outside the authorized closure.
3. Finish any requested work and report the result before closing. If you paused for input or the session changed, resolve the session and check its panes again.
4. As your last action, pass the verified session name explicitly:

   ```sh
   tuios kill-session "$session"
   ```

   If tuios returns `forbidden`, stop and report the missing permission. The command can end your pane before it returns. If execution survives an interruption, check `tuios ls --json` for the session and reverify the original pane identity before considering a retry.
