"""mvm settings: AWS account layout, image sizing, laptop paths. Override the env-backed ones with MVM_* vars.

Per-person values (AWS authentication, email, git name, workspace repos) are not in this public
repo: they come from the laptop settings file, read on demand by the accessors at the bottom.

Must stay compatible with macOS's /usr/bin/python3 (3.9): ssh and herdr run `mvm proxy` with a
minimal PATH where `env python3` resolves to it.
"""

import json
import os
import re
import socket
from pathlib import Path

from mvm_cli.mvm_errors import MvmError

OWNER = os.environ.get("MVM_OWNER", "kento")
REGION = os.environ.get("MVM_REGION", "eu-central-1")
# AWS CLI v2 with the `lambda-microvms` commands (2.35+). nix-darwin's comes first on PATH (see
# NIX_SYSTEM_BIN_DIR), ahead of older standalone installs in /usr/local/bin.
AWS_CLI = os.environ.get("MVM_AWS_CLI", "aws")

STACK_NAME = f"dev-microvm-{OWNER}"
IMAGE_NAME = f"dev-microvm-{OWNER}"
# Same name as the stack's ImageLogGroup; machine streams are `machine-<name>`.
MACHINE_LOG_GROUP = f"/aws/lambda-microvms/dev-microvm-{OWNER}"
BASE_IMAGE_ARN = f"arn:aws:lambda:{REGION}:aws:microvm-image:al2023-1"
# Baseline 8 GB / 4 vCPU, bursts to 32 GB / 16 vCPU, 32 GB disk.
IMAGE_MEMORY_MIB = 8192
# S3 pnpm store cache: key prefix in the artifact bucket. The stack grants the machines'
# execution role read/write under exactly this prefix and expires it (dev-microvm-stack.yaml).
PNPM_STORE_CACHE_PREFIX = "pnpm-store/"
# Shared machine registry: one MachineRecord per machine at <prefix><name>.json in the artifact
# bucket, so every laptop set up with `mvm setup` sees and reaches every machine.
MACHINE_REGISTRY_PREFIX = "machines/"
# Laptop ssh public keys (<prefix><key id>.pub), written by `mvm setup`. Machines authorize all of
# them; the stack grants the machines' execution role read access under exactly this prefix.
LAPTOP_SSH_KEYS_PREFIX = "ssh-keys/"
# Lock object serializing `mvm new` across laptops while it picks a name and a dev server port.
MACHINE_CREATION_LOCK_KEY = "locks/new-machine.json"
# A creation lock older than this is left over from a crashed `mvm new` and may be taken over.
# The locked section takes a few seconds; every AWS call in it is bounded well below this.
MACHINE_CREATION_LOCK_STALE_SECONDS = 60
# A name reservation that never got its MicroVM (run-microvm failed, laptop crashed) is dropped after this.
ABANDONED_RESERVATION_SECONDS = 600
# This laptop in shared records (createdOn) and in its ssh key id; MVM_LAPTOP_NAME overrides it.
LAPTOP_NAME = re.sub(
    r"[^A-Za-z0-9-]",
    "-",
    os.environ.get("MVM_LAPTOP_NAME") or socket.gethostname().split(".")[0],
)
HOOK_PORT = 9000
SSH_BRIDGE_PORT = 2222
# Each machine's dev server port (devServerPort), unique among this laptop's machines: `mvm
# forward` serves it at the same localhost port. Clear of the laptop's own cc-ext dev server
# (3002) and of cc-ext worktree ports (20000-29999, scripts/setup-worktree.sh).
DEV_SERVER_PORT_RANGE = range(3101, 3200)
MAX_LIFETIME_SECONDS = 8 * 3600

AWS_CONNECTOR_PREFIX = f"arn:aws:lambda:{REGION}:aws:network-connector:aws-network-connector"
# ALL_INGRESS cannot be combined with SHELL_INGRESS (token minting rejects it).
INGRESS_CONNECTORS = [f"{AWS_CONNECTOR_PREFIX}:HTTP_INGRESS", f"{AWS_CONNECTOR_PREFIX}:SHELL_INGRESS"]
EGRESS_CONNECTORS = [f"{AWS_CONNECTOR_PREFIX}:INTERNET_EGRESS"]

# Env vars copied by `mvm secrets push` into the MicroVM env secret (same set boxd injects).
# GITLAB_MR_WATCH_AWS_PROFILE is intentionally excluded: machines authenticate with their IAM
# execution role rather than a laptop AWS CLI profile.
SECRET_ENV_NAMES = [
    "AIRCALL_STAGING_EMAIL",
    "AIRCALL_STAGING_PASSWORD",
    "CI_JOB_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "DASHBOARD_MODULES_REGISTRY_TOKEN",
    "E2E_USER_PASSWORD",
    "GEMFURY_AUTH",
    "GITLAB_MR_WATCH_AWS_REGION",
    "GITLAB_MR_WATCH_SNS_TOPIC_ARN",
    "GITLAB_TOKEN",
    "JIRA_API_TOKEN",
    "JIRA_EMAIL",
    "LLM_GATEWAY_KEY",
    "LOKALISE_API_KEY",
    "STAGING_509_PASSWORD",
    "TYPESAFE_API_KEY",
]
# Secret names read from a differently named laptop env var (machine name -> laptop name).
# The Claude subscription token (`claude setup-token`) must not be CLAUDE_CODE_OAUTH_TOKEN on the
# laptop: it would replace the laptop's own Claude login, whose claude.ai connectors it cannot use.
# dashboard-v4's .npmrc reads the @dashboard GitLab package registry with DASHBOARD_MODULES_REGISTRY_TOKEN
# (since 2026-11-24, CE-10400); without it `pnpm install` fails with ERR_PNPM_FETCH_401. The GitLab
# personal token reads that registry too, so the machines get it under that name.
SECRET_ENV_LAPTOP_NAMES = {
    "CLAUDE_CODE_OAUTH_TOKEN": "MVM_CLAUDE_CODE_OAUTH_TOKEN",
    "DASHBOARD_MODULES_REGISTRY_TOKEN": "GITLAB_TOKEN",
}

# Non-secret laptop config baked into the image (zip name -> laptop path). Files that look like
# they hold a token or password are refused; secrets only travel through Secrets Manager.
LAPTOP_CONFIG_FILES = {
    "jira-config.yml": Path.home() / ".config/.jira/.config.yml",
    "ccstatusline-settings.json": Path.home() / ".config/ccstatusline/settings.json",
}
# Private laptop git checkouts baked into the image as git bundles (zip name -> checkout), since
# the build has no GitHub credentials. The current branch at HEAD is bundled, not the work tree.
LAPTOP_GIT_BUNDLES = {
    "herdr-vim-nav.bundle": Path.home() / "Documents/github/kentoje/herdr-vim-nav",
    # A pi package (`git:git@github.com:kentoje/pi-copy-mode.git` in ~/.pi/agent/settings.json).
    "pi-copy-mode.bundle": Path.home() / "Documents/github/kentoje/pi-copy-mode",
}
SECRET_LOOKING_LINE = re.compile(r"(?im)^\s*[\w.-]*(token|password|secret|api[_-]?key)[\w.-]*\s*[:=]\s*\S")

# The entry script, not this module: ssh's ProxyCommand, the aws-vault re-exec and the
# ~/.local/bin/mvm symlink all point at it. Resolved through that symlink.
SCRIPTS_DIR = Path(__file__).resolve().parent.parent
MVM_ENTRY_SCRIPT = SCRIPTS_DIR / "mvm"
SKILL_DIR = SCRIPTS_DIR.parent
IMAGE_DIR = SKILL_DIR / "image"
STACK_TEMPLATE = SKILL_DIR / "infra" / "dev-microvm-stack.yaml"
MVM_ON_PATH = Path.home() / ".local/bin/mvm"
# Fish completion: source next to the CLI, linked by `mvm setup` into fish's completions dir
# (gitignored in the dotfiles, like the other tool-owned completions there).
MVM_FISH_COMPLETION_SOURCE = SCRIPTS_DIR / "completions" / "mvm.fish"
MVM_FISH_COMPLETION_LINK = Path.home() / ".config/fish/completions/mvm.fish"

STATE_DIR = Path(os.environ.get("MVM_STATE_DIR", str(Path.home() / ".local/state/mvm")))
MACHINES_DIR = STATE_DIR / "machines"
# `mvm forward`: one ssh control socket (NAME.sock) and master log (NAME.log) per machine.
FORWARDS_DIR = STATE_DIR / "forwards"
SSH_KEY = Path.home() / ".ssh" / "id_ed25519_mvm"
KNOWN_HOSTS = Path.home() / ".ssh" / "known_hosts_mvm"
SSH_CONFIG = Path.home() / ".ssh" / "config"
SSH_HOST_SUFFIX = ".mvm"
# Herdr sidebar label prefix: keeps MicroVMs apart from boxd machines.
HERDR_LABEL_PREFIX = "aws-"
# Local tuios session per machine: named like its herdr label, so both sidebars name a machine alike.
TUIOS_SESSION_PREFIX = HERDR_LABEL_PREFIX
# tuios space the machine sessions are filed under: one rail heading for every machine.
TUIOS_MACHINE_SPACE = "mvm"
# The machine's own tuios session, where agents run; the local session's ssh window attaches it.
MACHINE_TUIOS_SESSION = "main"
# Where the image installs tuios (image/Dockerfile): ssh runs it without a login shell's PATH.
TUIOS_REMOTE_BINARY = "/home/dev/.local/bin/tuios"
# The machine's home and where mvm-bootstrap-workspace clones the workspaceRepos (`<group>/<repo>` below it).
MACHINE_HOME_DIR = "/home/dev"
MACHINE_GITLAB_ROOT = "/home/dev/Documents/gitlab/aircall"
# Coding agents `mvm agent` starts on a machine; each reads its model from its own config there.
MACHINE_AGENT_KINDS = ["claude", "omp", "pi"]

# Prepended to PATH: nix-darwin's aws (awscli2) and websocat win over older copies elsewhere.
NIX_SYSTEM_BIN_DIR = "/run/current-system/sw/bin"
# Appended to PATH: ssh and herdr run `mvm proxy` with whatever PATH they were started with.
EXTRA_PATH_DIRS = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")]

# Laptop settings file: untracked JSON with the per-person values below. MVM_SETTINGS_FILE overrides the path.
MVM_LAPTOP_SETTINGS_FILE = Path.home() / ".config/mvm/settings.json"


def mvm_laptop_settings_path():
    return Path(os.environ.get("MVM_SETTINGS_FILE") or MVM_LAPTOP_SETTINGS_FILE)


def read_mvm_laptop_settings():
    """Read laptop settings on demand; an absent file is allowed for environment-only callers."""
    path = mvm_laptop_settings_path()
    try:
        settings = json.loads(path.read_text())
    except FileNotFoundError:
        settings = {}
    except (OSError, ValueError) as error:
        raise MvmError(f"mvm settings file unreadable: {path}: {error}") from None
    if not isinstance(settings, dict):
        raise MvmError(f"mvm settings file unreadable: {path}: expected a JSON object")
    return settings


def read_mvm_laptop_setting(key, env_name=None):
    """Return one required laptop setting, preferring its environment override when present."""
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    path = mvm_laptop_settings_path()
    settings = read_mvm_laptop_settings()
    value = settings.get(key)
    if not value:
        override = f" (or set {env_name})" if env_name else ""
        raise MvmError(f"mvm settings missing {key}: add it to {path}{override}")
    return value


def aws_authentication():
    """Select persistent AWS authentication for CLI and independent SSH proxy processes.

    None preserves legacy environment/aws-vault behavior. An explicit selection never falls
    back to the personal awsVaultProfile (SSO). MVM_AWS_PROFILE allows a deliberate per-command
    profile override, such as an admin SSO profile for `mvm image build`.
    """
    override = os.environ.get("MVM_AWS_PROFILE")
    if override:
        return {"kind": "profile", "profile": override}
    settings = read_mvm_laptop_settings()
    if "awsAuthentication" not in settings:
        return None
    auth = settings["awsAuthentication"]
    if isinstance(auth, dict):
        if auth == {"kind": "default-chain"}:
            return auth
        if set(auth) == {"kind", "profile"} and auth["kind"] == "profile":
            profile = auth["profile"]
            if isinstance(profile, str) and profile.strip():
                return {"kind": "profile", "profile": profile.strip()}
    raise MvmError(
        f"mvm settings awsAuthentication invalid: {mvm_laptop_settings_path()}: "
        'use {"kind":"profile","profile":"NAME"} or {"kind":"default-chain"}'
    )


def aws_vault_profile():
    """aws-vault profile for AWS calls when awsAuthentication is unset (legacy interactive SSO)."""
    return read_mvm_laptop_setting("awsVaultProfile", "MVM_AWS_VAULT_PROFILE")


def owner_email():
    """Owner email: the stack's and image's owner tags, and git user.email on the machines."""
    return read_mvm_laptop_setting("ownerEmail", "MVM_OWNER_EMAIL")


def git_user_name():
    """git user.name on the machines (the WIP save at terminate commits with it)."""
    return read_mvm_laptop_setting("gitUserName", "MVM_GIT_USER_NAME")


def default_machine_agent():
    """Coding agent `mvm agent` starts without --agent: `defaultAgent` in the laptop settings, else pi."""
    agent = os.environ.get("MVM_DEFAULT_AGENT") or read_mvm_laptop_settings().get("defaultAgent") or "pi"
    if agent not in MACHINE_AGENT_KINDS:
        raise MvmError(
            f"mvm settings defaultAgent invalid: {agent!r}: use one of {', '.join(MACHINE_AGENT_KINDS)}"
        )
    return agent


def workspace_repo_paths():
    """GitLab repo paths (`group/repo`) every new machine clones; the first one is cloned and installed first."""
    repos = read_mvm_laptop_setting("workspaceRepos")
    if not isinstance(repos, list) or not all(isinstance(repo, str) and repo.strip() for repo in repos):
        raise MvmError(f"mvm settings workspaceRepos must be a list of GitLab paths: {mvm_laptop_settings_path()}")
    return [repo.strip() for repo in repos]
