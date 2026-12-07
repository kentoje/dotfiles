# dotfiles

## Screenshots

<img width="1920" height="1080" alt="SCR-20260627-ugeq" src="https://github.com/user-attachments/assets/40712719-8f65-4886-9d37-455fdf54e627" />


## Flow

Nix is in charge of managing the system configuration. The dotfiles are managed by stow and are symlinked to the home directory.

Homebrew is installed via Nix, and most of UI applications are installed if possible with Nix.

## Install

### Stow

Run stow in the current dotfiles directory which should be in `$HOME/dotfiles`

```bash
$ sudo ./setup/macos/setup.sh
```

### nix-darwin

Install nix

```bash
$ curl --proto '=https' --tlsv1.2 -sSf -L https://install.determinate.systems/nix | sh -s -- install
```

Install nix-darwin

```bash
$ nix run nix-darwin -- switch --flake ./.config/nix-darwin#<mac-mini_OR_macbook-pro>
```

Update nix packages

```bash
$ nix flake update ./.config/nix-darwin
```

Rebuild env

```bash
$ darwin-rebuild switch --flake <PATH_TO_FLAKE>#<HOSTNAME>
```

### SketchyBar on the Mac mini

Use SketchyBar 2.24.1 or later. This release moves animation updates onto the main thread, avoiding the background-thread code path seen in the 2.23.0 display reconfiguration deadlock.

Upgrade the Homebrew formula and restart the nix-darwin launch agent. Keeping the prior Homebrew installation makes rollback possible during verification.

```bash
brew trust --formula felixkratz/formulae/sketchybar
HOMEBREW_NO_INSTALL_CLEANUP=1 brew upgrade felixkratz/formulae/sketchybar
launchctl kickstart -k "gui/$(id -u)/org.nixos.sketchybar"
sketchybar --version
sketchybar --query bar
```

### Tmux

Install tmux plugins

```bash
$ git clone https://github.com/tmux-plugins/tpm ~/.tmux/plugins/tpm
$ nvim .config/tmux/tmux.config
```

Run plugin install with: `<C-TMUX_PREFIX>I`

### pi custom harness

The `pih` abbr runs pi against `.pi-custom-harness`, whose extensions import `effect`.
The lockfile is committed but `node_modules` is gitignored, so a fresh clone must install the deps or pi refuses to boot with `Cannot find module 'effect'`.

`setup/macos/setup.sh` does this for you; to run it on its own:

```bash
$ ./setup/macos/setup_pi_harness_deps.sh
```

### Pi agent status

Pi discovers `.pi/agent/extensions/agent-gossips/index.ts` (stowed into `~/.pi/agent/extensions/`) for agent-gossip and SketchyBar.
It is not listed in `settings.json`: pi deduplicates by unresolved path, so a listed copy loaded twice.
mvm machines do not link `extensions/`, so it never runs there.
It reports interactive sessions only, keeps working status until `agent_settled`, and refreshes every 15 seconds so idle agents reappear after the gossip server restarts.
Namespaced startup events preserve multiple live agents in the same directory.

Install Herdr's separately managed Pi integration on each machine:

```bash
herdr integration install pi
herdr integration status
```

Run `/reload` in each existing Pi session after installing or changing these integrations.
No agent or Herdr server restart is needed.

Run the gossip reporter's regression tests with:

```bash
bun test ./.pi/agent/extensions/agent-gossips/agent-gossips.test.js
```

### Pi task titles in TUIOS

The `.pi/agent/extensions/tuios-task-title.ts` extension gives an unnamed Pi session a short name based on its first task prompt.
The Agents sidebar and Cmd+E use that name as the task in `Project · concrete task`.
A name set with Pi's `/name` or TUIOS's `set-window --name` takes precedence.
Run `/reload` in an open Pi pane when it is idle to load the extension and derive a name from the session's first task prompt.
