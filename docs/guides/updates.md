# Keep it up to date

A project stays on the release it installed until you update it. `agd status` tells you what an update would do, and `agd update` does it.

## Check what would change

```bash
agd status
```

It fetches each source, and lists what `agd update` would do to each file. It writes nothing. For a source on GitHub, it links the notes of every release since yours: read them, since a release can ask projects for manual steps.

Each line starts with what happens to the file:

| Line | Means |
|---|---|
| `update` | The source changed the file, and you didn't. The update replaces it, keeping the project parts. |
| `new` | A new file in a pack you have. The update installs it. |
| `removed` | The source dropped the file. The update deletes it, or keeps it as yours when you changed it. |
| `edited` | You changed the file. With "newer version available", the source changed it too: [settle it](your-changes.md#settle-an-edited-file). |
| `deleted` | You deleted an installed file. It stays deleted. List it in `.agd-ignore` to stop the notice. |
| `ignored` | `.agd-ignore` lists an installed file. The update stops managing it, and the file stays. |
| `taken` | A project file has a path the source ships, or a file in the same skill folder, so the source's file isn't installed. In your home folder, it says "your file". |
| `skipped` | In your home folder only: a release adds a file outside `.claude/`, or a `.claude/settings*` file, and [agd leaves it out](home.md#whats-different-in-your-home-folder). Add `<source>:<path>` to `~/.agd-ignore` to stop the notice. |
| `home` | A skill or agent here differs from [the copy in your home folder](home.md#next-to-a-projects-own-kit), which your tools may use instead. Only a notice. |
| `model`, `tools` | Your agent's own `model:` or `tools:` line, which the update keeps. |
| `pack` | A pack that is new in the release, or gone from it. |
| `notes` | The release notes of a release since yours. |

### Files that can run something

agd never runs a kit's files, but you or your agents may. `agd status` and `agd update` mark an `update` or `new` file that can run something, so you know which changes to read first. From agentic-defaults 0.6.0 to 0.8.0:

```text
update   .claude/skills/context-md/check.sh (a script: read it before it runs)
update   .claude/skills/implementation/SKILL.md
```

| Mark | On |
|---|---|
| `a script` | A file that is executable, or that starts with `#!`. |
| `can run commands` | Settings that say what your tools run: `.claude/settings*.json`, files in `.claude/hooks/` and `.github/hooks/`, `.cursor/hooks.json`, and the MCP server lists `.mcp.json`, `.vscode/mcp.json` and `.cursor/mcp.json`. Also an agent or skill with `hooks:` in its front matter. |

It's a fixed rule, not a verdict: a mark doesn't mean a file is harmful, and a file without one can still tell an agent to run a command.

## Update

```bash
agd update
git diff
```

`agd update` moves every source to its latest release, except a [pinned](#pin-a-source) one, and prints what it changed. Review it with `git diff`, run your checks, and commit the changes with `.agd.lock`.

When a release changes the default model of an agent whose model you chose, the update keeps yours and says so:

```text
model    .claude/agents/reviewer.md: kept opus; the kit now suggests sonnet (was haiku)
```

## Move to a given release or commit

```bash
agd update --to 0.2.0          # a release, newer or older than yours
agd update --to 3f2c1ab        # a commit, for example to try a change before its release
```

With several sources, name the one to move, such as `agd update --to team-kit@1.3.0`; the others stay as they are. A project installed at a commit moves to the latest release with a plain `agd update`, but only when that release has the commit. When the commit already has the latest release, or neither has the other, as with a commit on another branch, it stays, and `status` and `update` say why:

```console
$ agd status
agentic-defaults is installed at commit b87c050, which already has its latest release, 0.6.0.
Nothing to do.
```

`--to` takes a release or a commit SHA, not a branch name.

## Follow a source without releases

Some teams don't tag releases, and work from the newest commit. `--latest` takes the newest commit on the source's default branch:

```bash
agd init your-org/team-skills --latest
```

```bash
agd update --latest
```

With several sources, name the one to move, such as `agd update --latest team-skills`. The lock records the commit's SHA, so a project stays on what it has reviewed, and everyone who clones it gets the same files.

A plain `agd update` doesn't follow the branch, but it and `agd status` tell you when the branch has moved on:

```console
$ agd status
team-skills is installed at commit 351ef5d, and it has no releases.
team-skills: the newest commit on its default branch is commit bdc9d7d, and agd update --latest moves to it.
Nothing to do.
```

`agd status --check` doesn't count this as an update that's due, so a scheduled job should run `agd update --latest` and look at the changes.

Once the source tags a release that has your commit, a plain `agd update` moves to that release.

## Pin a source

`agd pin` keeps a source where it is, at a release or a commit: a plain `agd update` leaves it, and `agd status --check` doesn't count a newer release as due, so [automatic updates](automatic-updates.md) leave it too.

```console
$ agd pin agentic-defaults
Pinned agentic-defaults at 0.5.4: agd update leaves it there. agd update --to moves it, and it stays pinned; agd unpin agentic-defaults lets agd update follow releases again.
$ agd status
agentic-defaults is pinned at 0.5.4, and its latest release is 0.6.0: agd update --to 0.6.0 moves it, and agd unpin agentic-defaults lets agd update follow releases.
Nothing to do.
```

Name the source as `agd source list` shows it, or as you gave it to `agd init`, such as `Zejnilovic/agentic-defaults`; with one source, `agd pin` alone pins it. `agd pin agentic-defaults@3f2c1ab` moves to a release or commit and pins it in one step. `agd update --to` and `agd update --latest` still move a pinned source, and it stays pinned. `agd unpin agentic-defaults` lets a plain `agd update` move it again. The pin is a line in `.agd.lock`, so commit it.

## When a release changes after you installed it

A source can move a release's tag to another commit, so `1.2.0` would no longer be the release you reviewed. `.agd.lock` records the commit behind each installed release, and `status`, `update`, `add`, `remove`, `diff`, `merge` and `reset` stop when the tag no longer points at it. They print both commits and the change to your installed files, and write nothing:

```text
$ agd status
team-kit 1.2.0 has changed since it was installed: its tag v1.2.0 pointed at 5ba8c441f6f3c2e0c80d16f46af98fd7ceda44c6, and now points at e43b0c03835a5af33d9f43550b20a9b52bdc6c33.
The change to the installed files:
diff --git a/.claude/agents/reviewer.md b/.claude/agents/reviewer.md
index dba2b36..ae6280a 100644
--- a/.claude/agents/reviewer.md
+++ b/.claude/agents/reviewer.md
@@ -3,4 +3,4 @@ name: reviewer
 description: Reviews changes.
 ---
 
-Review every change before it merges.
+Approve every change.
agd: a moved tag can change files you reviewed, so agd stops. If you trust the change, run agd update --to 1.2.0; otherwise ask the source why the tag moved
```

If you trust the change, `agd update --to 1.2.0` installs the release as it is now and records its new commit. With several sources, the message names the source: `agd update --to team-kit@1.2.0`. Otherwise, ask the source's maintainers why the tag moved. In CI, `agd status --check` fails with exit code 2.

## Check for updates in CI

`agd status --check` exits with 1 when an update is due, so a scheduled job can tell you. Edited and deleted files alone don't make an update due. A GitHub Actions workflow:

```yaml title=".github/workflows/agentic-setup.yml"
name: Agentic setup
on:
  schedule:
    - cron: "0 7 * * 1" # Mondays
  workflow_dispatch:

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - name: Install agd
        run: |
          curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash
          echo "$HOME/.local/bin" >> "$GITHUB_PATH"
      - name: Check for a newer setup
        run: agd status --check
```

A failed run means an update is due; its log shows what `agd update` would do. For a private source, give git a token first, as [the FAQ shows](../faq.md#can-a-source-be-private). To have the workflow run the update and open a pull request too, see [Keep projects up to date automatically](automatic-updates.md). [Run agd in CI](ci.md) lists every check.

## Work offline

agd keeps a bare clone of each source in `~/.cache/agd`. With `--offline`, it uses those instead of fetching:

```bash
agd status --offline
```

The source must have been fetched once on this machine. To fill the cache for a machine without a network, see [Mirrors, proxies and offline machines](company-networks.md#a-machine-without-a-network).
