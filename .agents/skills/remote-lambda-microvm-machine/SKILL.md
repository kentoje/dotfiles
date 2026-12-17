---
name: remote-lambda-microvm-machine
description: |
  Create and use Kento's dev machines on AWS Lambda MicroVMs (the `mvm` CLI), reach them over SSH, show their dev servers on the laptop, and use them in Herdr or tuios.
  Run Claude Code (Opus 5.5, Claude subscription), omp or pi on them, chosen per request ("using claude", "with omp").
  Use when the user says mvm, microvm, lambda microvm, lambda dev machine, or wants a boxd-like dev machine on AWS.
---

# Lambda MicroVM machine

One dev image, one machine per task, plain `ssh <name>.mvm`, Herdr or tuios on top.
The coding agent runs on the machine, not on the laptop: the laptop starts the machine and forwards the user's prompt to `claude`, `omp` or `pi` there (see Choosing the agent).
The machine reaches staging (identity API, AppSync schema) on its own: no tunnel, no copying.

## Commands

```bash
mvm new [NAME] [--ttl 8h] [--json]   # start a machine (random adjective-noun name if omitted), wait for ssh, add to herdr, open its tuios session
mvm attach NAME [--json]             # use a machine started on another laptop: check ssh, add to this laptop's herdr, open its tuios session
mvm rm NAME... [--discard]           # terminate (unpushed work is pushed first), remove from herdr and tuios
mvm ls [--json]                      # every laptop's machines: state, image, age, time left, laptop, herdr label, tuios session, ports
mvm ssh NAME [CMD...]                # same as ssh NAME.mvm [CMD...]
mvm tuios NAME                       # open the machine's tuios session aws-NAME again (after a dropped connection)
mvm agent NAME [--agent claude|omp|pi] [--cwd DIR] [--prompt-file FILE | PROMPT...]
                                     # start the agent live in the machine's tuios session, which the user watches
mvm forward NAME [PORT...] [--stop]  # reach the machine's dev servers at http://localhost:PORT
mvm logs NAME [-f] [--since 1h]      # the machine's logs: workspace setup, hooks, network doctor, WIP saves
```

- Use `--json` to read results (`mvm new --json` gives `name` and `devServerPort`).
  No command prompts.
- Every AWS call goes straight through the AWS CLI with the SSO profile `awsAuthentication` names (see AWS sign-in): no command and no ssh connection prompts while that SSO session lasts.
  If its token expires or is missing, MVM runs SSO login itself and retries the failed AWS call once, including for ssh, herdr and tuios reconnects.
  Let MVM attempt recovery before asking the user to sign in. Only if automatic recovery fails, give the user the exact login command from the error, then retry after they finish.
- Create one machine per task.
  Parallel `mvm new` runs are safe.
- A machine lives at most 8 hours (`--ttl`), then AWS terminates it.
  It keeps running while nothing is connected (laptop closed, herdr quit) and costs about $0.55/h until `mvm rm` or the cap.
- Do not remove a machine another session created: check `mvm ls` and ask first.

## Several laptops

Every laptop set up with `mvm setup` shares the machines: `mvm ls` lists them all (`LAPTOP` column: where each was started), and `ssh`, `forward`, `logs` and `rm` work on any of them.

- To use a machine started on another laptop in this laptop's herdr, run `mvm attach <name>`.
- Names and dev server ports are unique across laptops; `mvm new` on two laptops at once is safe.
- `mvm keys` lists the laptop ssh keys machines accept; `mvm keys remove <key id>` revokes a lost laptop.
  A machine started before the removal still accepts that laptop until it ends.
- A new laptop needs the dotfiles, the AWS CLI SSO profile (AWS sign-in), the settings file (Maintaining mvm), and `mvm setup` once.
  It reaches running machines right away: their sshd asks S3 for keys registered after they started.

## AWS sign-in

`mvm` runs the AWS CLI directly with the profile `awsAuthentication` names; aws-vault is not involved.
Define that profile in `~/.aws/config` in the `sso-session` format, never with `sso_start_url` inside the profile itself:

```ini
[sso-session <session>]
sso_start_url = https://<id>.awsapps.com/start
sso_region = <IAM Identity Center region>
sso_registration_scopes = sso:account:access

[profile <profile>]
sso_session = <session>
sso_account_id = <account id>
sso_role_name = <role>
```

- `aws sso login --sso-session <session>` signs in through the browser without the "Confirm this code matches" page.
  The legacy format (`sso_start_url` in the profile) uses the device-code flow, which shows that page at every login.
- The login stores a refresh token: the CLI renews the one-hour access token silently, so `mvm`, ssh and herdr keep working until the SSO session itself ends.
  Then sign in again.
- MVM automatically renews an expired or missing SSO token with `aws sso login --sso-session <session>` (`sso_session` of the configured profile); legacy SSO profiles use `--profile <profile>`.
  It opens the laptop's browser, where an existing access-portal sign-in normally completes the login without user input.
  Recovery waits at most 30 seconds (less for an AWS call with a shorter timeout), then MVM retries the failed AWS call once.
  Concurrent MVM commands share one login attempt per session. A 60-second cooldown prevents failed logins from repeatedly opening the browser; a manual login takes effect immediately.
- If automatic renewal fails or times out, MVM prints the exact command to run on the laptop. Give that command to the user so they can complete any browser sign-in, then retry the original MVM/SSH command after they finish.
  Do not keep launching login commands or switch to aws-vault.
- If a direct AWS CLI command outside MVM reports expired or missing SSO tokens, run `aws sso login --sso-session <session>` yourself and retry once after success; only ask the user if that login fails or requires browser interaction.
- Several profiles can share one session, and one login covers them all.
  Use the session name from hydra's aw-web README (`aws configure sso`), so its GraphQL schema download shares the same login.
- Write the start URL without the `/#` the access portal appends.
- Check the sign-in with `aws sts get-caller-identity --profile <profile>`.

## New machine

`mvm new` returns in about 20 seconds with the machine ssh-ready, in herdr and in the tuios rail.
The workspace setup continues in the background, usually for under a minute (`mvm logs <name> -f`, or `~/.local/state/mvm/bootstrap-status.json` on the machine, whose `phase` becomes `ready`):

- `conversation-center-ext` is cloned with its `.env.local` (staging), dependencies and Playwright Chromium.
- The other repos (`workspaceRepos` in the laptop settings) are cloned into `~/Documents/gitlab/aircall/<group>/<repo>`; they still need `pnpm install`.
- `~/dotfiles` is pulled, so pushed skill changes reach new machines.

On the machine:

- User `dev`, bash (not fish), no nix.
- No root: `sudo` cannot work. System packages go in the image (see Maintaining mvm).
- Node: fnm, default `NODE_VERSION` in the Dockerfile; each repo's pnpm comes from corepack.
  An interactive shell switches to the directory's `.nvmrc`, `.node-version` or `engines` on `cd`, and installs a missing version without asking (`mvm_use_node_for_cwd` in `image/rootfs/opt/mvm/etc/dev-bashrc-prelude.sh`), so a repo's Node bump never needs a new image.
  Non-interactive `ssh <name>.mvm 'cmd'` runs the default version: use `fnm exec --using=<repo dir> -- <cmd>` there.
- Tools: pnpm, bun, `pi`, `omp`, `claude`, `codex`, `herdr`, `tuios`, `nvim`, `lazygit`, `glab`, `gh`, `jira`, `uv`, rust, AWS CLI, `agent-browser` with Chromium.
  agent-browser launches the newest Playwright Chromium through `AGENT_BROWSER_EXECUTABLE_PATH=/opt/mvm/bin/mvm-playwright-chromium`: on its own it misses Playwright's arm64 layout and reports "Chrome not found".
- Every bash, including `ssh <name>.mvm 'cmd'`, has the secrets (`GITLAB_TOKEN`, `GEMFURY_AUTH`, `LLM_GATEWAY_KEY`, `AIRCALL_STAGING_EMAIL`, `AIRCALL_STAGING_PASSWORD`, ...) from `~/.config/mvm/env.sh`.
  Git and npm read them at runtime: never write a token into `~/.gitconfig`, `~/.npmrc` or a repo.
- The AWS CLI uses the machine's own role (env secret, logs, the pnpm cache, AppSync schema introspection, and `gitlab-mr-watch-events` SNS/SQS).
  Never copy laptop AWS keys onto the machine.
  That includes a repo's `.env.local` copied from the laptop: remove its `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` and `AWS_PROFILE` lines on the machine.
  Scripts that export the whole file, such as assets-page's `pnpm graphql:download`, would otherwise call AWS with those laptop keys instead of the role and fail with `ExpiredTokenException` or `AccessDenied`.
  `GITLAB_MR_WATCH_SNS_TOPIC_ARN` and `GITLAB_MR_WATCH_AWS_REGION` come from `mvm secrets push`; `GITLAB_MR_WATCH_AWS_PROFILE` is intentionally not pushed so `gitlab-mr-watch-events` authenticates through the machine's role.
- The open files limit is 1048576 (`ulimit -n`): `mvm-hook-server` raises Lambda's default of 1024, under which `pnpm install` failed with EMFILE.

## Choosing the agent

Three agents run on a machine; the user picks one per request, e.g. "/remote-lambda-microvm-machine using claude: fix CI-1234".

| Agent | Say | Model | Signs in with |
| --- | --- | --- | --- |
| `claude` (Claude Code) | "using claude", "with Claude" | Opus 5.5 (`claude-opus-5-5`, from `~/.claude/settings.json` in the image) | the Claude subscription: `CLAUDE_CODE_OAUTH_TOKEN` in the env secret |
| `omp` | "using omp" | `~/.omp/agent/config.yml` in the dotfiles (default role: Opus 5.5) | the LLM gateway (`LLM_GATEWAY_KEY`) |
| `pi` | "using pi" | `~/.pi/agent/settings.json` in the dotfiles | the LLM gateway (`LLM_GATEWAY_KEY`) |

- No agent named: `MVM_DEFAULT_AGENT`, then `defaultAgent` in the laptop settings, then `pi`.
- Unlisted agents (`codex`) are installed but have no sign-in on the machines.
- MCP servers on a machine: omp reads `.omp/agent/mcp.json` (a machine-only file; the laptop's omp has its own) and pi reads `machine-config/pi-mcp.json` in this skill (the image links it as `~/.pi/agent/mcp.json`).
  Both list only `aircall-personal-tools`: the laptop's other servers run from macOS paths or need a browser OAuth login per machine.
- No agent-gossips status reporting on a machine (its server runs on the laptop): omp's `extensions` setting is emptied by `/opt/mvm/etc/omp-machine-config-overlay.yml` (`PI_CONFIG_FILES` in every bash), and the image does not link pi's `extensions/` directory.
- Claude on a machine runs with `bypassPermissions`, like on the laptop, and never shows onboarding or the folder trust question under `/home/dev`.
  It does not ask to approve the organization's managed settings either: `mvm new`, `mvm attach` and `mvm agent --agent claude` copy the laptop's approval (`~/.claude/remote-settings*`, `scripts/mvm_cli/claude_managed_settings_approval.py`).
  When the organization changes its settings, approve once in claude on the laptop, then the next `mvm agent` carries it over; until then claude on a machine stops at "Managed settings require approval", which only the user can answer.
  It has the dotfiles skills (`~/.claude/skills`) but not the laptop's `CLAUDE.md`, hooks or MCP servers.
  Its ccstatusline status bar uses the laptop's `~/.config/ccstatusline/settings.json` captured at image build
  (the dotfiles copy is the fallback when absent). Rebuild the image to apply laptop layout changes to new machines.

### Live, in the user's tuios window (default)

```bash
mvm new --json                                                   # name, devServerPort
mvm agent <name> --agent claude --prompt-file ./prompt.md        # or: mvm agent <name> --agent omp 'fix the flaky test'
```

- It waits for the workspace setup (`phase` not `running`), so it can follow `mvm new` directly.
- The agent starts in the main `conversation-center-ext` checkout; `--cwd` picks another directory (absolute, `~/...` or relative to the home), e.g. a worktree.
- It refuses while `main` runs something else (`session main is busy running <cmd>`): the user stops it first, or use a separate machine.
- Follow-ups and reading progress: see tuios, A live agent the user watches.

### Headless, for a scripted result

`ssh <name>.mvm` is real OpenSSH: `scp`, `rsync` and `-L` work, and commands get the full environment.

```bash
scp ./prompt.md <name>.mvm:/tmp/prompt.md
ssh <name>.mvm 'cd <worktree> && claude -p --output-format json < /tmp/prompt.md'
ssh <name>.mvm 'cd <worktree> && omp -p < /tmp/prompt.md'
ssh <name>.mvm 'cd <worktree> && pi -p --mode json < /tmp/prompt.md'
```

Redirect stdin so the agent does not wait on it.
Follow-ups resume the same remote session (`claude -p --resume <session_id>`, `pi --resume <id>`, both from the first JSON result).
The laptop does not edit the checkout: the remote agent edits, tests, runs the dev server and drives `agent-browser` on the machine.

## Working on a ticket

The remote agent owns the task until its MR is ready for human review (`aircall-dev-flow`, through its readiness loop).
The laptop dispatches; it does not supervise, and the user should not need to steer between the prompt and the final report.

For `dashboard-extensions/conversation-center-ext` and `clients/assets-page`, use the repository's **poteto-mode** for remote tasks, including exploration and implementation.
Tell it to read and apply `.agents/skills/poteto-mode/SKILL.md` in that checkout or worktree.
pi and omp also accept `/skill:Poteto Mode` as the first line; never start a claude prompt with `/`: claude takes the first message as a slash command and drops the whole prompt, so the agent sits idle.
After `mvm agent`, read the screen within a minute (`capture-pane`, below) to confirm the agent is working and not stopped on a question.
The skills are committed in each repository and arrive with the clone; enabling the mode does not require an image rebuild.
Keep any exploration read-only and preserve the user's requested delivery scope.

The dispatch prompt (`--prompt-file`) must:

- Name `aircall-dev-flow` through phase 6.
  Tell the agent to open the MR as ready and immediately watch it with:
  - `gitlab-mr-watch-events` for webhook-enabled projects: `dashboard-extensions/conversation-center-ext`, `clients/assets-page`, and `clients/ask-aircall` (with automatic fallback to polling).
  - `gitlab-mr-watch-and-fix` for all other repositories.
  If the user requests a draft, tell the agent to keep it in draft until the user asks to mark it ready.
- Give the repo, the ticket key and whether it already exists (so it is not created again), the scope and the explicit non-goals.
- Give the machine's end time, `expiresAt` from `mvm ls --json`: the machine cannot read it, and the readiness loop stops 20 minutes before it.
- Pass on the user's own constraints verbatim, and nothing stricter.
  Never add "STOP at the readiness gate", "do not commit, push or open an MR" or "no babysitting / no pipeline watch" unless the user said so for this request.
  Use poteto-mode for the two repositories above; for other repositories, add a mode only when the user or repository asks for it.

```markdown
Follow the aircall-dev-flow skill through phase 6 (ready for human review) on this machine.
Open the MR as ready so configured Qodo and Bugbot reviews can run on creation, then immediately run <gitlab-mr-watch-events for conversation-center-ext / assets-page / ask-aircall, or gitlab-mr-watch-and-fix for other repos> on it.
Require both reviews for the latest commit before reporting readiness.
Repo: ~/Documents/gitlab/aircall/<group>/<repo>. Ticket: CI-1234 (already created, do not create another).
Scope: <what to change>. Non-goals: <what not to touch>.
The machine ends at <expiresAt from mvm ls --json>.
Do not merge or deploy.
```

Monitoring lives on the machine, inside the remote agent's turn, and only while its loop runs.
Never tell the user the laptop is watching the MR.
To check on it, read the remote screen (`capture-pane`, below) or run the read-only check once from the laptop: `python3 ~/.agents/skills/gitlab-mr-watch-and-fix/scripts/mr_readiness_check.py --project <encoded path> --iid <iid>`.

- `conversation-center-ext` worktrees go through `scripts/new-worktree.sh` (shared pnpm store, own `.env.local` and `PORT`).
- The GraphQL schema and `src/graphql-env.d.ts` are committed.
  When a change needs newer fields, run `pnpm graphql:download && pnpm graphql:generate` on the machine, and commit the result only with the change that needs it.
- `pnpm dev` logs in to staging with the injected staging credentials and loads real staging data; use it, not `pnpm dev:mock`, when the proof needs real data.
- Playwright e2e (conversation-center-ext, assets-page) reads `E2E_USER_PASSWORD` from the machine env (`mvm secrets push`); never write it into `.env.local`.
- A new dashboard-v4 worktree needs `pnpm graphql:generate` and `pnpm module-federation:generate` before Jest and `pnpm ts:check` pass; both outputs are gitignored.

## Dev server

Each machine has its own dev server port, `devServerPort` (3101-3199), unique among all laptops' machines and never the laptop's own 3002.
`mvm new` prints it, and `/etc/mvm/machine.json` on the machine has it.
The main checkout's `.env.local` sets it as `export PORT=31xx`, so `pnpm dev` uses it.
Keep the `export` form if you edit that file: with a plain `PORT=` line, new worktrees would inherit the machine's port instead of getting their own (20000-29999).

A dev server must outlive the ssh session, so detach it:

```bash
ssh <name>.mvm 'cd <checkout> && setsid -f pnpm dev > /tmp/dev.log 2>&1 < /dev/null'
```

Use `setsid -f`, not `setsid ... &`: a trailing `&` backgrounds the whole `cd && setsid` list in a subshell that keeps ssh's output open, so `ssh` hangs until the dev server stops.

- It is up when `/tmp/dev.log` shows `Local: http://localhost:<PORT>/`.
- Stop it with `pkill -f rsbuild-node`, not `pkill -f "rsbuild dev"`.
  A leftover server keeps its port, and a new one silently moves to the next free port: read the port from the log.
- On the machine, open it with `agent-browser open http://localhost:<PORT>/`.

### Show it on the laptop

The dev page loads assets and its HMR socket from absolute `http://localhost:<PORT>` URLs, so the laptop must use the same port number: use `mvm forward`, not a hand-made `ssh -L`.

```bash
mvm forward <name> <PORT>    # prints http://localhost:<PORT>/; re-running is harmless
mvm forward <name>           # every port the machine's dev user listens on (main checkout and worktrees)
mvm forward <name> --stop    # close them all
```

Flow: start the dev server, wait for its `Local:` line, run `mvm forward <name> <PORT>` on the laptop, and give the user the printed URL.
An agent running on the machine has no `mvm`: it reports the port, and the laptop runs `mvm forward`.

- A laptop port already in use is refused with the process or machine holding it.
  Without PORT arguments, busy ports are skipped with a warning.
- Worktrees with the same directory name on two machines get the same port: only one can be forwarded at a time.
- `mvm rm` and an ended machine close its forwards.
  After a laptop sleep or network drop they end within about 2 minutes: run `mvm forward` again.

## Herdr

Automatic: `mvm new` adds the machine as `aws-<name>` (an open herdr window connects on its own), `mvm rm` removes it, and a machine that hits its `--ttl` is removed by herdr's next reconnect or the next `mvm` command.
Herdr is per laptop: `mvm attach <name>` adds a machine started on another laptop.
Never run `herdr machine add|remove` for `.mvm` hosts by hand.
Herdr reconnects need working AWS credentials: a live SSO session for the `awsAuthentication` profile (see Troubleshooting).

## tuios

Automatic too: every machine gets a local tuios session `aws-<name>` in the space `mvm`, so all machines show in the rail under one `mvm` heading.
Its one window, `<name>.mvm`, is a plain ssh connection that shows the machine's own tuios session `main`.
The user watches and steers whatever runs in `main` from that window; no `tuios config apply` is ever needed.
The code is `scripts/mvm_cli/tuios_machine_session.py`.

### What `mvm new` does

1. Over ssh, on the machine:
   - writes `~/.config/tuios/config.d/mvm-laptop-window.toml`, which hides the machine's own rail and dock, so the window shows only the machine's pane;
   - in that file, sets the theme `catppuccin_mocha` with its background, so a machine's window never looks like a laptop pane (Melange).
     Pi's default `system` theme derives its colors from it; with no theme there, Pi fell back to raw ANSI colors (navy, olive, magenta);
   - creates the session `main` (starting the machine's tuios daemon), or gives an existing `main` a window if its last shell exited.
2. On the laptop, `tuios call new-session` creates `aws-<name>` in the space `mvm`, without a window.
   A session of that name left by an earlier machine is replaced, unless `mvm` runs inside it.
3. `tuios call new-window` adds the window `<name>.mvm`, which runs `ssh -t <name>.mvm /home/dev/.local/bin/tuios attach main --create --terminal-mode`.
   - Terminal mode: keys typed in the window go to the machine's pane, not to the machine's window manager.
   - No tuios grants (`none`): the window only runs ssh, and nothing in it can drive the laptop's tuios.
   - Kept open: when the connection drops, the window keeps its last lines and the exit status.
   - It does not take the focus.
4. It logs `<name>: tuios session aws-<name> (space mvm) shows the machine's session main`, and `mvm new --json` reports the session as `tuios` (`null` when none was opened).

It works the same from a tuios pane, from a terminal outside tuios, and from the dev-workflows support worker.
Without tuios installed the step is skipped; a stopped daemon or a refusal only logs a warning, and the machine is still created.

### Lifecycle

| When | What happens to `aws-<name>` |
| --- | --- |
| `mvm new` | Opened, as above. |
| `mvm ls` | The `TUIOS` column names the session when the laptop's daemon holds it. |
| `mvm tuios <name>` | Replaced by a fresh session and window; also rewrites the machine's config file and gives an empty `main` a window. Whatever runs in `main` keeps running. |
| `mvm rm <name>` | Closed. |
| `--ttl` reached | The window shows the closed connection; the next `mvm new` or `mvm ls`, or herdr's next reconnect, closes the session. |
| Session with no machine record | Closed by every prune: never create `aws-*` sessions in the space `mvm` by hand. |

`mvm` never closes the session it runs inside.

### Why a session and not a tuios host

Herdr's `herdr machine add` only saves a connection profile in its client state, and herdr has no permission model, so a new machine appears in its sidebar at once.
A tuios host link (`[hosts]` in the tuios config) is different: every pane can then read and type into that machine's sessions, so tuios treats a new host as giving panes more.
tuios holds such a change until the person runs `tuios config apply` in a terminal outside tuios, and refuses it from any pane, the support worker's included.
A session whose window only runs ssh gives no pane anything new, so tuios accepts it from anywhere.
The cost: local panes cannot address the machine as `<host>:<session>`.
A local agent types into the `aws-<name>` window instead (below), or runs the machine's own tuios over ssh: `ssh <name>.mvm /home/dev/.local/bin/tuios capture-pane -s main -w <window id>`.
Do not add `.mvm` machines to `[hosts]` or run `tuios hosts add` for them.

### A live agent the user watches

Start the agent with `mvm agent` (see Choosing the agent), then read and steer it:

```bash
mvm agent <name> --agent claude --prompt-file ./prompt.md
ssh <name>.mvm /home/dev/.local/bin/tuios capture-pane -s main   # read progress
# follow-up: the text, then Enter as a key once the agent shows its input box
tuios send-text -s aws-<name> -w <name>.mvm '<follow-up>'
sleep 1; tuios send-keys -s aws-<name> -w <name>.mvm Enter
```

- `mvm agent` types one line into `main`'s shell, e.g. `cd <checkout> && claude "$(cat /tmp/mvm-agent-prompt-....md)"`: the prompt file is the first message, with no quoting and no Enter racing the agent's start-up.
  For claude it first marks the directory as trusted in `~/.claude.json` (Claude asks again in every new directory); `pi --approve` trusts the checkout's project files.
- Read progress on the machine (`ssh ... tuios capture-pane -s main`): the laptop's `aws-<name>` window can show stale lines of an earlier agent.
- omp takes about 30 seconds to draw its interface on a fresh machine; it reports `working` meanwhile.
- After a follow-up, check with `capture-pane` that the text left the input box; if it is still there, send Enter again (an Enter right after pi started was once ignored).
- tuios refuses to type into a window that waits on a question (a dialog, a confirmation): only the user answers it there.
- To switch agents, quit the running one first (`/exit` in claude, ctrl+d in pi or omp): `mvm agent` refuses while `main` runs anything but its shell.
- The rail shows the agent's state (idle, done) on the `aws-<name>` window, reported through the nested client.
- The user types in the same pane: say before sending, and read the screen before typing over their input.
- Text goes to the focused pane of `main`: keep one agent there, and open other windows on the machine over plain `ssh <name>.mvm`.
- Never exit the shell in `main` (`exit`, a second ctrl+d): an empty `main` shows tuios's start screen, where typed text drives the machine's window manager.
- If the window shows a closed connection or that start screen, run `mvm tuios <name>`: it reconnects and gives an empty `main` a new window; an agent in `main` keeps running.

### Machines of the support workflow

The dev-workflows support worker creates its machines with `mvm new`, so each gets its `aws-<name>` session too.
Its agents run through the workflow's own ssh runner, not in `main`: the window shows `main`'s idle shell, not the job's agent.

### When the window looks wrong

- No `aws-<name>` session: `mvm new` logged why (tuios missing, daemon not running); run `mvm tuios <name>`.
- The window shows the machine's own rail and dock, or default colors instead of Catppuccin Mocha: `mvm new` could not reach the machine to write its config file (it logged `machine tuios not prepared`); `mvm tuios <name>` writes it and reattaches.
- tuios's start screen ("new window", "new session") inside the window: `main` lost its last window; `mvm tuios <name>`.
- The window ends with a closed connection: a network drop or the machine ended; `mvm ls` tells which, and `mvm tuios <name>` reconnects a live machine.
- A laptop that ran mvm before tuios sessions may still have `~/.config/tuios/config.d/mvm-hosts.toml` (host links): delete it, mvm no longer writes or cleans it.

## Unpushed work

When a machine is suspended or terminated (`mvm rm`, the `--ttl` cap), every checkout and worktree under `~/Documents` with uncommitted changes, untracked files or unpushed commits is pushed to GitLab as `wip/mvm/<name>/<branch>`.
Each is one snapshot commit on top of HEAD (message with `[CI-0000]`, pushed with `-o ci.skip`); gitignored files such as `.env.local` and `node_modules` are not included.
`mvm logs <name>` shows a line per pushed branch and a `FAILED` line per checkout that could not be saved.

- Recover on the laptop with `git fetch origin wip/mvm/<name>/<branch>`, and delete the ref once merged back.
- Save by hand on the machine with `mvm-save-wip-branches`.
- `mvm rm <name> --discard` skips the save at terminate.

## Troubleshooting

- `mvm logs <name>` (also after `mvm rm`): workspace setup, lifecycle hooks, network doctor, WIP saves.
- `ssh <name>.mvm` or `mvm forward` hangs or times out, or a command fails with `The SSO session associated with this profile has expired`: the AWS credentials do not resolve.
  MVM attempts automatic SSO renewal for expired, invalid or missing tokens before failing.
  If it reports `AWS SSO automatic login failed`, give the user the printed laptop login command, then retry after they finish (see AWS sign-in).
  For diagnosis, `aws sts get-caller-identity --profile <profile>` checks the `awsAuthentication` profile; direct AWS CLI commands do not use MVM's recovery.
- `mvm forward` says `could not connect`: the reason is in `~/.local/state/mvm/forwards/<name>.log`.
- Staging login fails on the machine: the network doctor's `identityApiStatus` in `mvm logs <name>` should be 400 (the request reached the auth app); anything else means the machine cannot log in to staging.
- gitlab.com web pages answer AWS IPs with 403; git over HTTPS and the API work.
- pnpm install is slow or broken right after a cache restore (`pnpm store cache:` line in `mvm logs`): ask before clearing the shared cache with `aws s3 rm --recursive s3://<ArtifactBucketName>/pnpm-store/ --profile <profile>`.
  The next machine installs cold and saves a fresh snapshot.
- Host key warnings: each machine gets fresh host keys; `mvm` forgets old ones in `~/.ssh/known_hosts_mvm`.
- `Permission denied (publickey)` from a laptop set up after the machine started: check that `mvm keys` lists the laptop, then look for `mvm-authorized-keys:` lines in `mvm logs <name>`.
- `mvm new` waiting for `mvm new` on another laptop: the creation lock frees itself within a minute if that laptop crashed.

## Maintaining mvm

```
infra/dev-microvm-stack.yaml   CloudFormation: artifact bucket (image builds, pnpm cache, machine registry, laptop keys), roles, env secret, logs
image/Dockerfile, image/rootfs the dev image (Ubuntu 24.04 arm64) and its files (/opt/mvm/bin hooks and helpers)
scripts/mvm, scripts/mvm_cli/  laptop CLI (Python stdlib); tests are *_test.py next to each module
scripts/completions/mvm.fish   fish completion, linked by `mvm setup`
docs/                          maintenance guides (docs/image-tool-versions.md: bump a tool such as Claude Code in the image)
```

Per-person values stay out of this public repo, in `~/.config/mvm/settings.json` on the laptop (`MVM_SETTINGS_FILE` overrides the path).
Create it before `mvm setup`:

```json
{
  "awsAuthentication": {"kind": "profile", "profile": "<AWS CLI SSO profile>"},
  "ownerEmail": "<work email>",
  "gitUserName": "<name for git commits>",
  "workspaceRepos": ["dashboard-extensions/conversation-center-ext", "<group>/<repo>"]
}
```

- `awsAuthentication`: how every AWS call authenticates, `mvm proxy` included, so herdr, tuios and ssh reconnect without prompts.
  `{"kind": "profile", "profile": NAME}` uses that AWS CLI profile (the SSO profile from AWS sign-in, or a `credential_process` profile for unattended use) and drops inherited credentials, `AWS_VAULT` included; `{"kind": "default-chain"}` uses the AWS SDK chain (EC2/ECS role).
  Either one never falls back to `awsVaultProfile`.
  `MVM_AWS_PROFILE=NAME` overrides it for one command.
- `awsVaultProfile` (legacy, only without `awsAuthentication`): `mvm` then re-runs itself under `aws-vault exec` with this profile (`MVM_AWS_VAULT_PROFILE` overrides it).
- `ownerEmail`: owner tag on the stack and image, and git `user.email` on the machines, with `gitUserName` as `user.name`.
- `workspaceRepos`: GitLab repos every new machine clones; keep `conversation-center-ext` first.
- `mvm image build` bakes the git identity and the repo list into the image: rebuild after changing them.

```bash
mvm setup           # once per laptop: deploy the stack, ssh key (registered for every machine), ~/.ssh/config block, PATH, completion
mvm secrets push    # copy the dev env vars from this shell into the machines' secret (rerun after rotating a token); vars absent from the shell keep their value
mvm image build     # new image version from image/ (about 6 minutes); new machines use the latest successful one
```

These three need administrator rights, which a scoped `awsAuthentication` profile does not have.
Run them with an admin AWS CLI profile: `aws sso login --profile <admin>`, then `MVM_AWS_PROFILE=<admin> mvm image build`.
`aws-vault exec <admin> -- mvm ...` does not work once `awsAuthentication` is set: the configured profile replaces inherited credentials.

- Tool versions, Claude Code's included, are pinned `ARG`s in `image/Dockerfile`: to update one, follow `docs/image-tool-versions.md`.

- Tests: `cd scripts && nix shell nixpkgs#zstd -c python3 -m unittest discover -s mvm_cli -p '*_test.py' -t .`, and again with `/usr/bin/python3` (3.9): ssh and herdr run `mvm proxy` with macOS's python.
- A new command or flag needs `scripts/completions/mvm.fish` too: `fish_completion_test.py` fails until it matches.
- Secret names come from `SECRET_ENV_NAMES` in `scripts/mvm_cli/mvm_settings.py`.
  No secret ever goes into the image, `image/rootfs`, `~/.gitconfig` or `~/.npmrc`.
- Claude's subscription token: create it with `claude setup-token` (browser login, valid one year) and keep it on the laptop as `MVM_CLAUDE_CODE_OAUTH_TOKEN` in `~/.config/fish/includes/private-vars.fish`; `mvm secrets push` stores it as `CLAUDE_CODE_OAUTH_TOKEN` (`SECRET_ENV_LAPTOP_NAMES`).
  Never name it `CLAUDE_CODE_OAUTH_TOKEN` on the laptop: it would replace the laptop's own Claude login, whose claude.ai connectors it cannot use.
  Running machines read the secret at start only: a new token reaches new machines.
- Private GitHub repos the image needs are git bundles of laptop checkouts (`LAPTOP_GIT_BUNDLES`): `herdr-vim-nav`, and the pi package `pi-copy-mode`, whose ssh URL the Dockerfile rewrites to its bundle for `pi update`.
- AWS: the account of the `awsAuthentication` profile, region `eu-central-1`; `mvm` needs AWS CLI >= 2.35 and `websocat` (nix-darwin).
- Keep the laptop's herdr on the image's `HERDR_VERSION` (Dockerfile): with a mismatch, `herdr machine add` may replace the remote server or stop being prompt-free.
- The laptop's tuios and the image's `TUIOS_VERSION` may differ: the laptop's window only runs ssh, and the machine's own tuios client draws inside it.
  The window runs that client by its path, `/home/dev/.local/bin/tuios` (`TUIOS_REMOTE_BINARY` in `mvm_settings.py`): keep the image installing it there.
- Machine names live in the shared machine registry, `machines/<name>.json` in the artifact bucket (`scripts/mvm_cli/shared_machine_registry.py`); `~/.local/state/mvm/machines/` is each laptop's mirror of it.
  Records are only created when absent and replaced or deleted in the version read (S3 conditional requests), and cleanup forgets a machine only after AWS confirms it ended.
  `locks/new-machine.json` serializes `mvm new` across laptops; laptop keys are `ssh-keys/<key id>.pub`, read by `image/rootfs/opt/mvm/bin/mvm-authorized-keys`.
- Unit tests never reach AWS: a real AWS call inside them fails, so use `install_fake_artifact_bucket` and `isolate_machine_mirror` (in the `*_test.py` files).
- The pnpm store cache (`image/rootfs/opt/mvm/bin/mvm-pnpm-store-cache`) is shared and writable by every machine: a compromised machine could poison later installs, beyond what the lockfile checks.
- Lambda MicroVM quirks: every process runs with `no_new_privs` (no sudo), `/etc/hosts` is read-only, image identifiers must be ARNs, `ALL_INGRESS` cannot be combined with other ingress connectors, and the `/run` hook must finish within 60 seconds.
