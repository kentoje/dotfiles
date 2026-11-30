---
name: growthbook-cli
description: Manage GrowthBook feature flags, revisions, targeting rules, environments, and profiles with the official growthbook CLI. Use when the user mentions GrowthBook, feature flags, rollouts, targeting rules, or the growthbook CLI.
---

# GrowthBook CLI

Use the `growthbook` CLI (v1+) to inspect and manage feature flags, rules, revisions, and experiments via the GrowthBook REST API.

## Installation

Check first:

```bash
command -v growthbook && growthbook --version
```

Install on macOS via Homebrew (or npm):

```bash
brew install growthbook/tap/growthbook
# or: npm install -g growthbook
```

## Authentication and Profiles

Authenticate with a Personal Access Token (`secret_user_...`) or Secret Key (`secret_...`) from GrowthBook Settings -> API Keys.
Do not pass a Key ID (`key_...`) as the bearer token; the API rejects it with `401 Invalid API key`.
Never print, commit, or persist raw tokens or `~/.config/growthbook/` files.

For self-hosted instances, point `--server-url` at the **API host** with the `/api` suffix (not the web UI host, which returns HTML).
Use named profiles to keep staging and production separate:

```bash
growthbook profiles set staging --server-url https://gb-api.staging.example.com/api --bearer-auth "$GBCLI_STAGING_BEARER_AUTH"
growthbook profiles set prod --server-url https://gb-api.example.com/api --bearer-auth "$GBCLI_BEARER_AUTH"
growthbook profiles list
growthbook whoami --no-interactive
```

When credentials live in Fish universal variables (`GBCLI_BEARER_AUTH`, `GBCLI_STAGING_BEARER_AUTH`), run commands through `fish -c` so the variables resolve without exposing their values.

## Useful Commands

Always pass `--no-interactive` in scripts and agent runs, and `-o json` (with optional `--jq`) for structured output.
Use `--dry-run` to preview write requests before executing.

### Inspect flags, projects, and environments

```bash
# List all feature keys
growthbook features list --profile staging --all -o json --jq '.id' --no-interactive

# Inspect one flag (project, tags, environments, rules)
growthbook features get --profile staging --id my-flag -o json --no-interactive

# List projects, environments, and SDK connections
growthbook projects list --profile staging -o json --no-interactive
growthbook environments list --profile staging -o json --no-interactive
growthbook SDK-connections list --profile staging -o json --no-interactive
```

### Create a boolean flag (disabled by default)

Always inspect an existing sibling flag first to match its `project`, `tags`, and environment IDs.
List every environment with `"enabled": false` so the flag starts off everywhere.
Pass JSON via `--body` from a temporary file (and remove the temp file afterward) to avoid shell quoting issues:

```bash
cat <<'EOF' > /tmp/gb-flag.json
{
  "id": "my-rollout-flag",
  "valueType": "boolean",
  "defaultValue": "false",
  "environments": { "production": { "enabled": false } },
  "tags": ["my-tag"],
  "description": "Short description of what this flag gates."
}
EOF
growthbook features create --profile staging --body "$(cat /tmp/gb-flag.json)" -o json --no-interactive
rm -f /tmp/gb-flag.json
```

### Toggle, target, and manage revisions

```bash
# Toggle an environment on or off
growthbook features toggle --profile staging --id my-flag --environments '{"production": true}' --no-interactive

# Draft revision workflow (preferred when reviews or targeting rules are needed)
growthbook feature-revisions create --profile staging --id my-flag --title "Enable for test company" --no-interactive
growthbook feature-revisions add-rule --profile staging --id my-flag --version-param 2 \
  --rule '{"type": "force", "value": "true", "condition": "{\"companyId\": {\"$in\": [123]}}", "environments": ["production"]}' \
  --no-interactive
growthbook feature-revisions publish --profile staging --id my-flag --version-param 2 --no-interactive

# Revert to an earlier revision
growthbook features revert --profile staging --id my-flag --revision 1 --no-interactive
```

### Generate TypeScript types

```bash
growthbook generate-types --profile staging --output ./src/generated --no-interactive
```

## Safety Rules

- Confirm the target profile (`staging` vs `prod`) before any create, toggle, rule change, or publish.
- Keep new production flags disabled (`defaultValue: "false"`, `enabled: false`) until the consuming code is deployed.
- Run `growthbook <group> <command> --help` to verify exact flags before mutating resources.
