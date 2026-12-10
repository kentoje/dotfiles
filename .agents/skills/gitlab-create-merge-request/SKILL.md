---
name: gitlab-create-merge-request
description: >
  Create a GitLab merge request (draft or ready) with the glab CLI, targeting the
  project's default branch (main or master), with the first commit message as the
  title and a verified Markdown description. Use when the user asks to open an MR
  for the current branch, or after completing work that needs review.
---

# Create Merge Request

Create a GitLab merge request for the current branch, targeting the project's default branch.
Never assume `main`: dashboard-v4's default branch is `master`.

```bash
TARGET=$(glab repo view -F json | python3 -c 'import json,sys; print(json.load(sys.stdin)["default_branch"])')
```

## Draft or ready

- **Ready** is the default. Omit `--draft` so Qodo and Bugbot can run automatically when the MR opens.
- **Draft** (`--draft`) only when the user explicitly requests it.

## Checks before the MR is ready

Before creating a ready MR, or before marking a draft ready, run the checks the repository's `AGENTS.md` requires (dashboard-v4: `pnpm ts:check` after TypeScript changes) and wait for them to pass.
A failure is a code problem on this branch: fix it here, do not skip the check, and do not open a second MR.
Do not invent other stand-in checks.

## Steps

1. Get the first commit message of the current branch (compared to the default branch):

   ```bash
   git log "origin/$TARGET..HEAD" --reverse --format="%s" | head -n 1
   ```

2. Write the description as Markdown in a file with real line breaks. For example:

   ```text
   ## Summary
   - Describe the implementation

   ## Verification
   - State the checks that passed
   ```

   Pick **one** creation mode; do not mix them:

   ```bash
   # A. Explicit title and body. Branch must already be pushed.
   glab mr create -t "<TITLE>" --description-file /tmp/mr_body.md -b "$TARGET" -y

   # B. Derive title and body from commits. Pushes the branch.
   glab mr create --fill --fill-commit-body -b "$TARGET" -y
   ```

   If the installed CLI lacks `--description-file`, use `-d "$(cat /tmp/mr_body.md)"` in bash or zsh, or `-d (cat /tmp/mr_body.md)` in fish. Pass the file contents with real line breaks.
   Add `--draft` to either mode only when the user requests a draft.
   Keep the MR in draft until the user asks to mark it ready with `glab mr update <MR_ID> --ready`.

## glab flag rules

Check `glab mr create --help` before reaching for a flag - `glab` is not `gh`, and
the installed version may predate a flag that exists upstream.

- **`--fill` with both `-t` and `-d` is a hard error**: `usage of --title and
  --description overrides --fill`. Mode A above drops `--fill` for that reason.
- **`--fill-commit-body` requires `--fill`**: `--fill-commit-body should be used
  with --fill`.
- **`--template` is mutually exclusive** with `-d`, `--fill`, and
  `--related-issue`, and is absent from older builds.
- Non-interactive runs need either `-t` or `--fill`, otherwise:
  `--title or --fill required for non-interactive mode`.
- `--fill` implies `--push`; mode A does not, so push first.

## Attaching a screenshot/image (optional)

Use `--attach ./screenshot.png` with `glab mr create` or `glab mr update` when the installed CLI advertises it. This experimental flag uploads the file and adds its reference to the description.

For an explicit upload, use the target project's uploads endpoint with multipart `--form`:

```bash
glab api -X POST "projects/<URL-ENCODED-TARGET-PROJECT-PATH>/uploads" --form "file=@./screenshot.png"
```

Add the returned `markdown` field to the description.

## Verify the created description

After creation, fetch the MR and inspect the description before reporting success:

```bash
glab mr view <MR_ID> --output json
```

The returned `description` must contain real newlines and Markdown markers such as `##` and `-` as separate lines. If it contains literal `\n`, repair it immediately using a body file with real line breaks:

```bash
glab mr update <MR_ID> --description-file /tmp/mr_body.md -y
glab mr view <MR_ID> --output json
```

Use the same `-d` fallback if the installed `glab mr update` lacks `--description-file`. Report the MR after verifying the description.
