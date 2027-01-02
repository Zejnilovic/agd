# Changelog

What changed in agd. The next version's changes are collected here; each released version's notes are on its GitHub release.

Version numbers: **major** when the lock or `packs.txt` format changes and projects or sources need manual steps, **minor** for new commands or options, **patch** for fixes.

A bullet can end with the issues it touches: `(#12)` means this release fixes #12, `(ref #20)` means a related change that leaves #20 open, and they combine as `(ref #20, ref #11, #12)`. When the release is out, each issue gets a comment, and the fixed ones are closed.

## 0.6.0 (2027-01-02)

- `agd verify --base` warns when an agent's `tools:` line changed since that commit, and names the tools the agent gained and lost, so a pull request can't quietly let a reviewer run commands. A removed line warns too, since an agent without one may get every tool. `--strict` makes it an error, so a check that uses it can now fail on such a change. [Check pull requests](https://zejnilovic.github.io/agd/guides/verify/) (#21)
- `agd status` and `agd update` mark changed and new files that can run something: scripts, also those without the executable bit, hook and MCP server settings, and agents or skills with `hooks:` in their front matter. The marks show in the automatic-updates pull request too. [Files that can run something](https://zejnilovic.github.io/agd/guides/updates/#files-that-can-run-something) (#22)
- `agd init`, `adopt`, `pin` and `unpin` take a source on another git host by name: `git.corp.example/team/kit` is `https://git.corp.example/team/kit.git`, with nested groups too, as on GitLab. The host needs a dot, and a folder with that path comes first. `.agd.lock` keeps the full URL, as before. [A kit on your own git host](https://zejnilovic.github.io/agd/guides/company-networks/#a-kit-on-your-own-git-host) (#5)
- `agd show <kit>` prints what a kit offers before you install it: its description, releases, the agd it needs, and its packs with their agents and skills. It takes a kit as `agd init` does, and writes nothing in the project. [show](https://zejnilovic.github.io/agd/reference/commands/#show) (#4)
- Kits can describe themselves with `description`, `homepage` and `keywords` lines in `packs.txt`. They are optional, and older agd ignores them, so a kit that adds them still installs with any agd. `agd check` warns about a malformed one. [packs.txt](https://zejnilovic.github.io/agd/sources/#packstxt) (ref #4)
- agd runs from PowerShell and CMD on Windows, as an experiment. Each release now has `agd-<version>-windows-x64.zip` and `-arm64.zip`, with an `agd.exe` that runs agd with the Git Bash of Git for Windows, and `irm https://raw.githubusercontent.com/Zejnilovic/agd/main/install.ps1 | iex` installs or updates it. agd's tests now run on Windows too, except those of its questions in a terminal. [PowerShell and CMD](https://zejnilovic.github.io/agd/install/#powershell-and-cmd) (ref #20)
- agd's scripts keep LF line endings in every clone. Git for Windows writes CRLF by default, and an agd cloned that way didn't start in WSL. (ref #20)

## 0.5.7 (2026-12-26)

- `agd update` checks every source before it changes a file. When a later source couldn't be fetched, had moved its tag or needed a newer agd, the update used to stop with the earlier sources' files changed and `.agd.lock` not. The next update then took those files for your edits, and `agd verify` said the lock was edited by hand. Now the project stays as it was, also when agd can't write one of the files, and Ctrl-C while it writes takes effect only after the lock is saved.
- `agd init` and `agd add` check that they can write every file before they write the first, and Ctrl-C while they write takes effect only after the lock is saved. They used to stop partway, for example when the project had a file named `.claude/skills`, and the next run then took the files already written for the project's own and left them out of the lock.
- A command that can't write `.agd.lock` stops with exit code 2. `add`, `remove`, `source remove`, `adopt`, `pin`, `unpin`, `merge` and `reset` used to report success.
- `agd status` shows a path that two sources would both add as `taken` for the second one, as `agd update` treats it, not as `new` for both.
- `agd verify` no longer says "the lock was edited by hand" about a file you edited or deleted before an update that changed or dropped it. `agd update` keeps such a file's older version in the lock, so the message now says that, and which command settles it. It still blames a hand edit when the source never had the version in the lock. For a missing file that the release dropped, it no longer suggests `agd reset`, which can't bring it back. The checks and exit codes are the same.

## 0.5.6 (2026-12-08)

- `agd verify` stops with exit code 2 on an empty `--base`, as an unset CI variable gives, and on `--strict` without `--base`, which only makes that comparison's warnings errors. Both used to pass without comparing anything. Leave both out on runs that have no base; agd-action does so from the release that runs this agd.
- When the `--base` commit is missing, `agd verify` suggests a fetch that works for a remote's branch: `git fetch origin main` for `origin/main`, not `git fetch origin origin/main`. With `--offline`, a cache without the installed commit says to run without `--offline`.

## 0.5.5 (2026-12-08)

- Spaces and tabs at line ends no longer count as edits, as line endings and trailing blank lines already didn't. A file an editor trimmed on save still gets updates, and `agd verify` passes it; with `--base`, whitespace in a `## This project` section doesn't count as a change either. [Editors and formatters](https://zejnilovic.github.io/agd/guides/your-changes/#editors-and-formatters) shows an `.editorconfig` section that keeps editors away from installed files, and what it can't stop. (#19)
- agd reads `.agd.lock` and `.agd-ignore` with CRLF line endings, as a Windows checkout gives them with Git for Windows' default, `core.autocrlf=true`. A CRLF lock stopped `status` and `update` as if a tag had moved, and failed `agd verify`; a CRLF `.agd-ignore` ignored nothing. Spaces at line ends no longer stop an ignore pattern from matching either, and `agd verify --base` counts only changed paths and patterns in `.agd-ignore`, not comments, blank lines or line endings.

## 0.5.4 (2026-12-02)

- `agd verify` reports changes to the files agd manages that no agd command made, for a pull request check: kit text edited by hand, a lock edited to match, a deleted file. With `--base <commit>`, it also warns about a changed `## This project` section, `.agd-ignore` or source, and `--strict` makes those errors. Each problem is one line with its file and line, which agd-action's `mode: verify` shows on the pull request. [Run agd in CI](https://zejnilovic.github.io/agd/guides/ci/) lists every check agd and the action offer. [Check pull requests](https://zejnilovic.github.io/agd/guides/verify/) (#18)

## 0.5.3 (2026-11-30)

- A plain `agd update` no longer goes back from a commit to an older release. A project installed at a commit, for example with `--latest`, moved to the latest release even when the commit already had it, and deleted every file added since. Now it moves only to a release that has the commit; otherwise it stays, and `status` and `update` say why. `agd status --check` no longer counts that as due, so the automatic-updates workflow doesn't propose it.
- `agd pin <source>` keeps a source at its release or commit: a plain `agd update` and `agd status --check` leave it. `agd pin <source>@<version>` or `@<commit>` moves it there first, `agd update --to` and `--latest` still move it, and `agd unpin <source>` lets updates follow releases again. The pin is a `pin <source>` line in `.agd.lock`; agd before 0.5.3 drops it when it rewrites the lock. [Pin a source](https://zejnilovic.github.io/agd/guides/updates/#pin-a-source)
- The [automatic-updates workflow](https://zejnilovic.github.io/agd/guides/automatic-updates/) is one step, `uses: Zejnilovic/agd-action@v1`, from the new GitHub Action [agd-action](https://github.com/Zejnilovic/agd-action). It does what the copied workflow did, signed commit included, and each agd release moves it to the new agd, so there's no version or checksum to bump by hand. Pin it to a commit and let Dependabot propose each new version, if you want to review them. Replace your copy of `agd-update.yml` with the new one.

## 0.5.2 (2026-11-16)

- The [automatic-updates workflow](https://zejnilovic.github.io/agd/guides/automatic-updates/) commits through GitHub's API, which signs the commit, instead of pushing with git. It now works in a repository whose ruleset requires signed commits on every branch. Executable files may lose their mode, and the pull request lists them. Copy the new `agd-update.yml` to get it. (#15)
- The FAQ and the [home guide](https://zejnilovic.github.io/agd/guides/home/#copilot-cli) cover Copilot CLI, from real sessions: what it reads from a kit, and how to point it at `~/.claude/` when it doesn't load a home kit.

## 0.5.1 (2026-11-02)

- `--latest` is for sources that don't tag releases. `agd init --latest`, `agd adopt --latest` and `agd update --latest` take the newest commit on the source's default branch, and record its SHA in `.agd.lock`. With several sources, name the one to move: `agd update --latest team-kit`. A plain `agd update` doesn't follow the branch; `status` and `update` say when it has moved on. `agd check --latest` doesn't require a release tag.
- A new guide, [Move from skills.sh](https://zejnilovic.github.io/agd/guides/from-skills-sh/), rewrites a skills.sh repository as a kit source and moves projects over. The FAQ compares agd with similar tools.
- `agd init` stops when the packs it would install have no files, instead of reporting "Installed ... 0 files" and writing a lock. A repository in another layout, such as `skills/<name>/SKILL.md`, used to get that success message. A release whose files are all ignored or taken still installs, as before.
- `agd check` reports the same case as an error: no pack lists a file.
- A kit's skill folder installs whole or not at all. When a project already has a file in it, `init`, `add` and `update` report every file of the folder as `taken` and install none, so a project's skill and a kit's no longer mix, and agd no longer writes through a linked skill folder. An ignored file doesn't count, and a folder agd already manages part of keeps updating file by file.
- The FAQ explains how agd and [skills.sh](https://www.skills.sh/) fit together.

## 0.5.0 (2026-11-01)

- `--home` works in your home folder, for every project on your machine: `agd --home init`, `agd --home update` and so on. It's a way to name the folder, so `-C ~` and running in `~` get the same rules. [Install for every project](https://zejnilovic.github.io/agd/guides/home/) explains them.
- In your home folder, `agd init` without a source installs [agentic-home](https://github.com/Zejnilovic/agentic-home), a kit made for it, whose `kit-authoring` skill guides an agent through creating a kit. `AGD_HOME_SOURCE` replaces its URL.
- In your home folder, agd installs only under `.claude/`, and never a `.claude/settings*` file, because other files could load or run in every project: a root `CLAUDE.md`, `.zshenv`, `.ssh/authorized_keys`. `init` and `add` stop on a kit with such a file, and print the `.agd-ignore` lines that take only the kit's skills. A release that adds one skips it, with a notice, and updates the rest; files agd already manages there keep updating. `agd adopt` stops there too.
- A release with a path that has a `.`, `..` or `.git` folder can't be installed anywhere. GitHub refuses such paths, but another git host could serve them, to write outside the project or into its `.git/hooks`.
- `agd status` in a project notes each skill or agent it installed that differs from the copy in your home folder, which your tools may use instead. It doesn't change the exit code.
- Outside a git work tree, agd no longer advises you to commit or to use `git diff`. In your home folder, `taken` says "your file".
- A new guide, [Create a kit](https://zejnilovic.github.io/agd/guides/create-a-kit/), goes from an empty repository to a first release, with what makes a good kit. The docs now use one set of words: a kit is what agd installs, and a kit source, or source, is the repository that holds it.
- `agd check` warns about a `tools:` entry in a kit file, and about a `## This project` section in a file other than an `AGENTS.md`, since both belong to the project.

## 0.4.0 (2026-10-28)

- `agd init` in a terminal asks which packs to install, unless `--with` names them. It lists each pack with its file count, the packs it needs and its agents and skills; you type numbers or names, or press Enter for every pack. With fzf installed, you pick them in fzf (Esc installs nothing). Packs come with the packs they require, and agd says which it added. Without a terminal, or with `--yes`, agd installs every pack as before, so scripts are unchanged.
- agd notices when a source moves a release's tag. `.agd.lock` records the commit behind each installed release in a new `commit <source> <sha>` line, and `status`, `update`, `add`, `remove`, `diff`, `merge` and `reset` stop when the tag points elsewhere, printing both commits and the change to the installed files. `agd update --to <version>` accepts the release as it is now. A lock without the line gets it the next time agd writes the lock, without a warning. It stays `agd-lock 1`: older agd reads it, and drops the line when it rewrites the lock.
- `agd update --to` works in a project with several sources: `--to <source>@<version>` (or `@<commit>`) moves that source and leaves the others as they are. A bare `--to <version>` there still stops, and says how to name the source. Tab completion offers `<source>@<version>` when there are several sources.
- `agd check [<folder>]` checks a source before you release it, so a mistake shows up there rather than in a project's install. It reads the working tree with the parsing installs use, and reports a path that doesn't exist, a folder without its `/`, a file in two packs, a `requires` that names no pack, a `requires` cycle, a path with spaces or quotes, a missing release tag and a `min-agd` newer than agd, one line each, with the line of `packs.txt`. It exits with 1 on an error. Lines it doesn't know, packs without files and, under a kit folder, files in no pack are warnings. It writes nothing and fetches nothing.
- Each release's `agd`, `agd-<version>.tar.gz` and `SHA256SUMS` have a build provenance attestation, so `gh attestation verify agd --repo Zejnilovic/agd` shows that this repository's Release workflow built the file you downloaded. The workflow checks it on Linux, macOS and Windows; `install.sh` is unchanged.
- `agd uninstall` takes agd out of a project in one step: it removes every source, deletes the installed files you haven't changed and `.agd.lock`, and leaves `.agd-ignore` and the cache. It lists what it will do first, asks about each file you changed (delete it, or keep it as yours) and asks once more before writing anything. Without a terminal it needs `--yes`, which keeps every changed file.

## 0.3.0 (2026-10-27)

- Tab completion for bash and zsh: `agd completion bash|zsh` prints the script, for example `source <(agd completion zsh)` in `~/.zshrc`, and Homebrew installs it. It completes commands, options, packs to add or remove, installed paths and source names from the lock, and the releases of any source, asking it with `git ls-remote` (only cached ones with `--offline`). It writes nothing, not even to the cache.

## 0.2.0 (2026-10-25)

- `agd feedback [<note>]` reports a problem with installed kit files to the source that owns them, without telemetry. It finds the source from the kit files the note names, adds the source version, the agd version, the OS and whether the project changed each file, and opens a pre-filled issue in the browser with `gh`, or prints a link to one. Nothing is posted until you submit it. Without a note, it asks which kit files (picked in fzf when it is installed, or by number), what went wrong, what you expected and how the task ended; when you're not sure of the file and several sources are installed, it asks which source. For a source not on GitHub, it prints the report.
- The release archive leaves out agd's own agentic setup (`AGENTS.md`, `CLAUDE.md`, `.claude/`, `.local_context/`, `.agd.lock`, `CONTEXT.md`).

## 0.1.2 (2026-10-24)

- Install agd without Homebrew: `install.sh` installs or updates it with only bash and git (`curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash`), and each release now has the plain `agd` script and `SHA256SUMS` to download by hand.
- agd has a documentation site, https://zejnilovic.github.io/agd, with the idea behind agd, guides and a reference. `agd --help` links it, and the hint to upgrade agd for a newer source covers installs without Homebrew.

## 0.1.1 (2026-10-24)

- `agd status` no longer calls every pack "new" after a project moves from a release without `packs.txt`, such as agentic-defaults 0.3.0, and doesn't mention a new pack whose files `.agd-ignore` keeps out.
- Replacing a file with another source's copy no longer dead-ends. When the file has your changes, or `.agd-ignore` gave it away from another source after an update, `agd init <source>` lists it and asks first; `--yes` skips the question.

## 0.1.0 (2026-10-24)

- First release. `agd init`, `adopt`, `status`, `update`, `add`, `remove`, `diff`, `merge`, `reset`, `source list` and `source remove`, for any git repository laid out as a source, with agentic-defaults as the default.
- Updates keep a project's own parts of installed files: an agent's `model:` and `tools:` lines, and a `## This project` section at the end of a Markdown file. Files changed anywhere else are reported, never overwritten.
- Sources install at a release (`@1.2.0`) or a commit (`@<sha>`), and several sources can share a project, with `.agd-ignore` choosing between them where they ship the same path.
- Bash 3.2 and Git Bash, with only git and POSIX tools.
