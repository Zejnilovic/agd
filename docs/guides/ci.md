# Run agd in CI

agd answers four questions in CI, each with a command, and three of them with a mode of the GitHub Action [agd-action](https://github.com/Zejnilovic/agd-action).

## Which check

| You want to know | Command | agd-action | Run it on | Guide |
|---|---|---|---|---|
| Is an update due? | `agd status --check` | `mode: check` sets the `due` output | a schedule | [Check for updates in CI](updates.md#check-for-updates-in-ci) |
| What would the update change? | `agd update` | `mode: pull-request`, the default, opens or updates a pull request | a schedule | [Update automatically](automatic-updates.md) |
| Did a pull request change kit files outside agd? | `agd verify --base <commit>` | `mode: verify` annotates the changed lines and sets `tampered` | every pull request | [Check pull requests](verify.md) |
| Is my kit ready to release? | `agd check` | none | the source's pushes and pull requests | [Try it before you release](../sources.md#try-it-before-you-release) |

`agd status --check`, `agd verify` and `agd check` exit with 0 when all is well, 1 when they found something, and 2 when they couldn't check, for example because a source can't be fetched. They write nothing in the project, so they are safe on any branch. Only `agd update` changes it.

## The GitHub Action

One step installs the agd release that this version of the action pins, checks the download against its SHA-256, and runs the mode:

```yaml
      - uses: actions/checkout@v5
      - uses: Zejnilovic/agd-action@v1
        with:
          mode: verify
```

| Input | Default | What it does |
|---|---|---|
| `mode` | `pull-request` | `pull-request` runs `agd update` when an update is due, commits it to a branch and opens or updates a pull request. `check` only sets `due`. `verify` runs `agd verify` and annotates what it finds. |
| `branch` | `agd-update` | `pull-request`: the branch the update is committed to. Each run replaces it. |
| `token` | `github.token` | `pull-request`: the token that commits and opens the pull request. A GitHub App's or a person's token makes your checks run on it. |
| `base` | the pull request's base | `verify`: the commit to compare with. The action fetches it when the checkout doesn't have it. Empty checks only the files, as on a push. |
| `strict` | `false` | `verify`: `true` makes a changed `## This project` section, `tools:` line (from agd 0.6.0), `.agd-ignore` or source an error, not a warning. |
| `fail` | `true` | `verify`: `false` keeps the step green on an error, for a later step or job that uses `tampered`. |

| Output | Value |
|---|---|
| `due` | `check` and `pull-request`: `true` when an update is due, else `false`. |
| `pr-number`, `pr-url` | `pull-request`: the pull request opened or updated, if any. |
| `tampered` | `verify`: `true` when `agd verify` reported an error or a warning, else `false`. |

The job's permissions:

- `check` and `verify` only read: `contents: read`.
- `pull-request` needs `contents: write` and `pull-requests: write`, and a repository setting that lets workflows open pull requests: see [Permissions](automatic-updates.md#permissions).

[Which agd it runs](automatic-updates.md#which-agd-it-runs) explains how the action follows agd's releases, and how to review each one first. For a private source, give git a token in a step before the action, as [the FAQ shows](../faq.md#can-a-source-be-private).

## Without the action

On another CI system, or where only some actions may run, install agd yourself and run the command. Pin the release, so a new agd reaches CI when you choose:

```bash
curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash -s -- --version <x.y.z>
export PATH="$HOME/.local/bin:$PATH"
agd verify --base "$BASE_COMMIT"
```

`$BASE_COMMIT` stands for your CI's name for the pull request's base, and the clone must have that commit. If it is empty, agd stops with an error instead of skipping the comparison, so leave `--base` out on runs that have no base, such as pushes. [The install script](../install.md#the-install-script) lists its options, and [Check a download](../install.md#check-a-download) how to check what it fetched.

## In a kit's repository

A source checks itself with `agd check` before each release. It needs the release tags, so fetch them:

```yaml title=".github/workflows/check-kit.yml"
name: Check the kit

on:
  push:
  pull_request:

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
      - name: Install agd
        run: |
          curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash
          echo "$HOME/.local/bin" >> "$GITHUB_PATH"
      - name: Check the kit
        run: agd check
```

A source that projects install with `--latest`, and that tags no releases, runs `agd check --latest` instead.
