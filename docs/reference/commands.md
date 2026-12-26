# Commands

```text
agd [-C <dir> | --home] [--offline] <command> [<arguments>]
```

| Option | Does |
|---|---|
| `-C <dir>` | Works in `<dir>` instead of the current folder. |
| `--home` | Works in your home folder, for [every project on this machine](../guides/home.md). Can't be used with `-C`. |
| `--offline` | Uses the cached copy of each source instead of fetching it. Each source must have been fetched once. |
| `--version` | Prints agd's version. |
| `--help` | Lists the commands. |

## show

```text
agd show [<source>][@<version>|@<commit>] [--latest]
```

Shows what a kit offers before you install it: its description, homepage and keywords, its releases, the agd it needs, and its packs with their agents and skills. It names a source as [`init`](#init) does, and shows agentic-defaults without one.

```console
$ agd show your-org/team-kit
team-kit 0.1.0
Reviews of API changes, as our team does them.

source   https://github.com/your-org/team-kit.git
homepage https://github.com/your-org/team-kit
keywords api review
releases 0.1.0

Packs:
  review (2 files): api-reviewer agent, api-review skill

Install it with agd init your-org/team-kit
```

It shows the latest release, the release or commit after `@`, or with `--latest` the newest commit on the default branch, as it also does for a source without releases. It fetches the source into [the cache](files.md#the-cache), and writes nothing in the project. The description, homepage and keywords are the kit's own words, from [its `packs.txt`](../sources.md#packstxt).

## init

```text
agd init [<source>][@<version>|@<commit>] [--latest] [--with <pack>,...] [--yes]
```

Installs a source in the project, and writes `.agd.lock`.

- **`<source>`** is a GitHub `owner/repo`, a `host/owner/repo` on another git host, a git URL (`https://...`, `ssh://...`, `git@host:...`) or a local folder. `git.corp.example/team/kit` means `https://git.corp.example/team/kit.git`: the host needs a dot, and groups can nest, as in `gitlab.example.com/group/subgroup/kit`. A folder with that path here comes first. `.agd.lock` keeps the full URL. Without it, agd installs agentic-defaults, or the URL in `AGD_SOURCE`. In your home folder, it installs agentic-home, or the URL in `AGD_HOME_SOURCE`, and [stops on a kit with files outside `.claude/`, or a `.claude/settings*` file](../guides/home.md#when-agd-stops).
- **`@<version>`** installs that release, such as `@1.2.0`; **`@<commit>`** a commit, by its SHA. A commit that isn't on a branch needs its full SHA. Without either, agd installs the latest release; a source without releases needs a commit or `--latest`.
- **`--latest`** installs the newest commit on the source's default branch, for a source that doesn't tag releases. See [Follow a source without releases](../guides/updates.md#follow-a-source-without-releases).
- **Packs.** In a terminal, agd lists the source's packs, with their agents and skills, and asks which to install: numbers or names, or Enter for every pack. With [fzf](https://github.com/junegunn/fzf) installed, you pick them in fzf: Tab picks several, Ctrl-A all, Enter confirms, Esc installs nothing. A source with one pack isn't asked about. [Choose packs](../guides/packs.md) shows it.
- **`--with`** installs only the named packs, and the packs they require, without asking.
- **`--yes`** installs every pack without asking, and replaces files without asking where `.agd-ignore` gives a path from one source to another. Without a terminal, agd installs every pack too.

In a project that is already set up, `init <source>` adds another source. It stops when the new source ships a path another source installed; [choose one in `.agd-ignore`](../guides/combine-sources.md#when-two-sources-ship-the-same-path). Paths where the project already has its own file are skipped and listed as `taken`, and so is the rest of a skill folder with such a file.

agd stops, and writes nothing, when the packs it would install have no files, for example because the repository doesn't use the [source layout](../sources.md#the-layout), or when it can't write one of the files, for example because a file is where the source has a folder. Once it starts writing, Ctrl-C waits until the files and `.agd.lock` are done.

## adopt

```text
agd adopt [<source>][@<version>|@<commit>] [--latest]
```

Starts managing a copy of a source made by hand or by agentic-defaults' old `scripts/sync.sh`, without changing a file. `--latest` compares the copy with the newest commit on the source's default branch. Without `@<version>` or `--latest`, agd reads agentic-defaults' release from the first line of `AGENTS.md`. See [Adopt a copy](../guides/adopt.md). It stops in your home folder, where a copy of agentic-defaults doesn't belong.

## status

```text
agd status [--check]
```

Shows what `agd update` would do, file by file, and links the release notes of GitHub sources. Like `update`, it [marks files that can run something](../guides/updates.md#files-that-can-run-something). It writes nothing in the project. With `--check`, it exits with 1 when an update is due, for CI. [The lines it prints](../guides/updates.md#check-what-would-change). In a project, it also [notes a skill or agent](../guides/home.md#next-to-a-projects-own-kit) that differs from the copy in your home folder, without changing the exit code.

## update

```text
agd update [--to [<source>@]<version>|<commit> | --latest [<source>]]
```

Updates every source to its latest release, except a [pinned](#pin-unpin) source, and a source at a commit that the latest release doesn't have, keeping the project parts of each file and leaving edited files alone. `--to` moves to the given release, newer or older, or to a commit; it doesn't take branch names. `--latest` moves to the newest commit on the source's default branch. When the project has several sources, `--to` names the one to move, as `<source>@<version>` or `<source>@<commit>`, `--latest` names it as `--latest <source>`, and the others stay as they are. In your home folder, it [leaves out](../guides/home.md#whats-different-in-your-home-folder) a file outside `.claude/`, or a `.claude/settings*` file, that a release adds, with a `skipped` line.

It checks every source before it changes a file. When it can't fetch one, or can't write one of the files, it stops and leaves the project as it was. Once it starts writing, Ctrl-C waits until the files and `.agd.lock` are done.

If an installed release's tag has moved to another commit since it was installed, `update` stops and shows the change, as do `status`, `add`, `remove`, `diff`, `merge` and `reset`. `--to <version>`, or `--to <source>@<version>` with several sources, accepts the release as it is now. See [When a release changes after you installed it](../guides/updates.md#when-a-release-changes-after-you-installed-it).

## pin, unpin

```text
agd pin [<source>][@<version>|@<commit>]
agd unpin [<source>]
```

`pin` keeps a source at its installed release or commit: a plain `update` leaves it, and `status --check` doesn't count it as due. The source is its name, or what `init` was given, such as an `owner/repo`; with one source it can be left out. `@` moves the source to that release or commit first, as `update --to` does. `update --to` and `update --latest` still move a pinned source, and it stays pinned. `unpin` lets a plain `update` move it to the latest release again. See [Pin a source](../guides/updates.md#pin-a-source).

## add

```text
agd add [<source>:]<pack>
```

Installs a pack, and the packs it requires, from the installed release. Name the source when two sources have a pack of that name. Like `init`, it stops and writes nothing when it can't write one of the files, and Ctrl-C waits until the files and `.agd.lock` are done.

## remove

```text
agd remove [<source>:]<pack>
```

Removes a pack. Files you changed stay, as project files. Refuses while another installed pack requires it.

## diff

```text
agd diff <path>
```

Shows your changes to an installed file since it was installed, then the source's changes to it up to the release a plain `update` would move to.

## merge

```text
agd merge <path>
```

Merges the source's latest version of a file into your edited copy, and records the file as at that version. Exits with 1 when the merge has conflicts, which it marks in the file.

## reset

```text
agd reset [<path>] [--yes]
```

Puts installed files back as the installed release has them, dropping edits, `model:` and `tools:` lines, but keeping a "This project" section where the source's file has one. Brings back deleted files. Without a path, resets every installed file. Lists what it would drop and asks first; without a terminal, it needs `--yes`.

## source

```text
agd source list
agd source remove <name>
```

`list` shows each source with its version, URL and installed packs, and `pinned` after a pinned source. `remove` removes a source and its files; files you changed stay, as project files. It refuses while another source's installed packs require the source.

## uninstall

```text
agd uninstall [--yes]
```

Takes agd out of the project: removes every source, deletes the installed files you haven't changed (and folders left empty), and removes `.agd.lock`. It leaves `.agd-ignore` and the cache. It lists what it would do first, and writes nothing before you answer. For each file you changed, it asks whether to delete it or keep it as a project file (Enter keeps it; `a` deletes it and the rest, `k` keeps it and the rest), then asks once more for the whole change. Without a terminal it needs `--yes`, which keeps every file you changed. It doesn't fetch anything, so it works offline.

## check

```text
agd check [<folder>] [--latest]
```

Checks a source before you release it: its `packs.txt`, the paths in each pack, `requires`, release tags and `min-agd`, in the working tree of `<folder>` (default: the current folder), so it runs before you tag. `--latest` doesn't require a release tag, for a source projects install with `--latest`. It parses `packs.txt` as installs do, prints one line per error or warning, and exits with 1 when there is an error. No file in any pack is an error, since installs stop on it. A file in no pack is a warning when the root is a kit folder; with `root .`, files outside the packs stay out on purpose. A `tools:` entry in a kit file, or a `## This project` section in a file other than an `AGENTS.md`, is a warning too, since those belong to the project. It writes nothing and fetches nothing. See [Try it before you release](../sources.md#try-it-before-you-release).

## verify

```text
agd verify [--base <commit>] [--strict]
```

Reports changes to the files agd manages that no agd command made, for a pull request check: kit text edited outside the project's parts, a lock that lists another file version than the installed release's, a deleted file. With `--base`, it also warns when a `## This project` section, an agent's `tools:` line, `.agd-ignore` or a source changed since that commit; `--strict` makes those errors and works only with `--base`, and an empty `--base` is an error. Files in `.agd-ignore` aren't checked. It prints one line per problem, `<error|warning> <kind> <path>[:<line>] <message>`, and exits with 1 when there is an error. It writes nothing, and fetches the sources as `status` does. See [Check pull requests](../guides/verify.md).

## feedback

```text
agd feedback [<note>]
```

Reports a problem with installed files to the source that owns them, as a GitHub issue you review before posting. `<note>` is a Markdown file anywhere, describing what went wrong, for example `notes.md`. Without a note, agd asks a few questions in the terminal instead. agd never posts anything itself.

- **Which source.** agd looks for installed paths in the note, such as `.claude/agents/reviewer.md` (but not `reviewer.md.bak`), and sends the report to their source. A note that names no installed file goes to the only source; with several sources, name a file. A note that names files of two sources stops: split it.
- **The issue.** The title is the note's first `# ` heading, or "Feedback on" the first file it names. The body lists the source and its version, the agd version, the OS, each named file and whether the project changed it, and then the note.
- **With `gh` installed,** agd runs `gh issue create --web`, which opens the issue in your browser to edit and submit; if gh fails, for example before `gh auth login`, agd prints the link instead. **Without it,** agd prints a link to a pre-filled new issue. When the report is too long for a link, agd prints the body to paste and a link with only the title.
- **A source not on GitHub** gets the title and body printed, with the source's URL.

```text
$ agd feedback notes.md
Open this link to file the report on Zejnilovic/agentic-defaults. Nothing is posted until you submit it there.

https://github.com/Zejnilovic/agentic-defaults/issues/new?title=The%20reviewer%20skips%20the%20context%20check&body=Source%3A%20agentic-defaults%200.4.0%0Aagd%3A%200.2.0%0AOS%3A%20Darwin%2025.6.0%0A...
```

### Without a note

In a terminal, `agd feedback` asks which installed files the problem is about, what went wrong, which becomes the title, what you expected, and how the task ended. It builds the report from the answers and writes nothing in the project. Without a terminal, it stops and asks for a note.

- **Picking files.** With [fzf](https://github.com/junegunn/fzf) installed, agd lets you search the installed files in fzf: Tab picks several, Enter confirms. Without it, agd lists them by number, and you type one or more, such as `5 7`.
- **Files of two sources.** agd asks again: pick the files of one source, and report the others separately.
- **Not sure which file.** Press Esc in fzf, or Enter at the numbers. With several sources installed, agd then asks which source the report is for.

```text
$ agd feedback
Which kit files is it about?
  1) .claude/agents/analyst.md
  ...
  7) .claude/agents/tester.md
  ...
  25) CLAUDE.md
Numbers, such as 2 or 2 5, or Enter if you're not sure: 7
What went wrong? One line; it becomes the title: It wrote 40 tests for one small function
What did you expect? Enter to skip: A few tests for the behavior that matters
How did the task end? 1) done, 2) partly done, 3) failed, Enter to skip: 2

Open this link to file the report on Zejnilovic/agentic-defaults. Nothing is posted until you submit it there.

https://github.com/Zejnilovic/agentic-defaults/issues/new?title=It%20wrote%2040%20tests%20for%20one%20small%20function&body=Source%3A%20agentic-defaults%200.4.0%0A...
```

Notes and answers can hold private code or names. Read the issue before you submit it.

## completion

```text
agd completion bash
agd completion zsh
```

Prints the shell's tab completion script. It completes commands and options; from the project's `.agd.lock`, the packs to add or remove, installed paths for `diff`, `merge` and `reset`, and source names; and the releases for `update --to` (as `<source>@<version>` when the project has several sources) and `init <source>@`, which it asks each source for with `git ls-remote`, for up to 3 seconds, adding the cached ones. With `--offline`, it offers only the cached releases. Completing writes nothing, not even to the cache, so it doesn't offer the packs of a source that isn't installed yet. Homebrew installs the scripts; otherwise [turn it on in your shell](../install.md#tab-completion).

## Environment

| Variable | Does |
|---|---|
| `AGD_SOURCE` | The URL of the default source, instead of agentic-defaults. |
| `AGD_HOME_SOURCE` | The URL of the default source in your home folder, instead of agentic-home. |
| `AGD_CACHE` | The folder for cached sources. The default is `$XDG_CACHE_HOME/agd`, or `~/.cache/agd`. |

## Exit codes

| Code | Means |
|---|---|
| `0` | Done. |
| `1` | `status --check`: an update is due. `merge`: the merge left conflicts. `check`: the source has an error. `verify`: a kit file was changed outside agd. |
| `2` | An error, such as a wrong argument, a missing lock or a source agd can't fetch. The message says what to do. |
