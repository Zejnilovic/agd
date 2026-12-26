# Check pull requests

The files agd installs tell your agents what to do. `agd verify` reports when a change to them didn't come from agd: a kit file edited by hand, a lock edited to hide that, a deleted file. Run it on every pull request, and require a review from the people who own the agentic setup.

## What it reports

```text
agd verify [--base <commit>] [--strict]
```

It checks every file in `.agd.lock` against the source, except those [`.agd-ignore`](../reference/files.md#agd-ignore) lists:

| Kind | Level | Means |
|---|---|---|
| `kit` | error | The file's kit text differs from the source's. The project's parts don't count: an agent's `model:` and `tools:` lines, and a closing `## This project` section. Neither do line endings, spaces at line ends or trailing blank lines. |
| `lock` | error | `.agd.lock` lists a file version that isn't the installed release's. When the source never had that version, the message says the lock was edited by hand, for example to make an edited file look installed. Otherwise an update probably left a file you edited or deleted at its older version, and the message says how to settle it. |
| `deleted` | error | A file agd manages is missing. |

With `--base`, it also compares with that commit, for example a pull request's base:

| Kind | Level | Means |
|---|---|---|
| `section` | warning | A `## This project` section changed. It's the project's to change, but the agents follow it. Line endings, spaces at line ends and trailing blank lines don't count. |
| `tools` | warning | An agent's `tools:` line changed. It's the project's to change, but it decides what the agent can do. The message names the tools gained and lost. A removed line counts too, since an agent without one may get every tool. The order of the tools, and one line or a list, don't. |
| `ignore` | warning | `.agd-ignore`'s paths and patterns changed. agd stops managing the files it lists, and verify skips them. Comments, blank lines, line endings and spaces at line ends don't count. |
| `source` | warning | A source was added or removed, or its URL changed. The other checks trust the lock's sources, so a lock pointed at a fork would pass them. |

`--strict` makes those warnings errors, and works only with `--base`. It exits with 1 when there is an error, 0 otherwise, and 2 when it can't check. An empty `--base` is an error too, so a CI variable that turns out empty can't skip the comparison without a word. It writes nothing. Like `agd status`, it fetches the sources; a moved tag doesn't stop it, since it checks against the commit the files were installed from.

On a pull request that edited a reviewer agent, gave another agent more tools, deleted a skill, ignored an agent and changed the project's stage, against agentic-defaults 0.6.0:

```text
$ agd verify --base main
warning ignore  .agd-ignore:1 .agd-ignore changed since main: agd stops managing the files it lists, and agd verify skips them
error   kit     .claude/agents/reviewer.md:44 kit text differs from agentic-defaults 0.6.0: agd diff .claude/agents/reviewer.md shows how, and agd reset .claude/agents/reviewer.md puts it back
warning tools   .claude/agents/security-reviewer.md:6 the agent's tools changed since main: it can now also use Bash, Write
error   deleted .agd.lock:54 .claude/skills/tdd/SKILL.md is missing: agd reset .claude/skills/tdd/SKILL.md puts it back, or list it in .agd-ignore
warning section AGENTS.md:56 the "## This project" section changed since main: the agents follow it too, so review it
Checked 45 kit files: 2 errors, 3 warnings.
```

Each problem is one line: its level, its kind, the file and line to look at, and a message. A `lock` or `deleted` problem points at the file's line in `.agd.lock`. Scripts and the GitHub Action read these lines; every other line starts with another word.

A pull request from `agd update`, or from the [automatic-updates workflow](automatic-updates.md), passes `agd verify --strict` with `--base` set to the pull request's base.

## On GitHub

[agd-action](https://github.com/Zejnilovic/agd-action) runs it with `mode: verify`, and shows each problem on the pull request's changed lines:

```yaml title=".github/workflows/agd-verify.yml"
name: Check the agentic setup

on: pull_request

permissions:
  contents: read

jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: Zejnilovic/agd-action@v1
        with:
          mode: verify
```

The action compares with the pull request's base, and fetches it when the checkout doesn't have it. Add `strict: true` to fail on the warnings too. The action's [README](https://github.com/Zejnilovic/agd-action#readme) lists its other inputs, and how to ask for an approval only when it finds something, with its `tampered` output. [Run agd in CI](ci.md) has every check side by side.

For a private source, give git a token in a step before the action, as [the FAQ shows](../faq.md#can-a-source-be-private).

## Require a review

`agd verify` reports; it doesn't stop anyone who can change the workflow that runs it. A pull request can edit `.github/workflows/agd-verify.yml` too. Two GitHub settings close that:

1. Make the check required: in a ruleset or branch protection rule for your main branch, turn on **Require status checks to pass** and add `verify`.
2. Give the agentic setup owners. In `.github/CODEOWNERS`, name the people or team who review agent instructions for the lock, the ignore file, every file agd manages, and `.github/` itself. Then turn on **Require review from Code Owners** in the same rule.

This prints the lines for a team, `@your-org/agent-owners`:

```bash
{ printf '%s @your-org/agent-owners\n' /.agd.lock /.agd-ignore /.github/
  awk '$1 == "file" { print "/" $3, "@your-org/agent-owners" }' .agd.lock; } >> .github/CODEOWNERS
```

Run it again after an update that adds files, or name the folders, such as `/.claude/`, instead of the files. Update pull requests then need an owner's review too, which is the point: they change your agents' instructions.

## What it doesn't check

- Files agd doesn't manage: hooks in `.claude/settings.json`, `.mcp.json`, and a project's own agents and skills. CODEOWNERS covers them.
- An agent's `model:` line. It's the project's to set; review it in the diff.
- Whether you trust a source. It checks files against the sources in the lock, and warns when those change.
