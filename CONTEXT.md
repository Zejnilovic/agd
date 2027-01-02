# agd

## Purpose

A CLI that installs agentic setups (instructions, agents, skills, hooks) from git repositories, called sources, into projects, and keeps them up to date without overwriting the project's own edits. agentic-defaults is the default source; in a home folder it is agentic-home. Users are developers running it on their own projects.

Not responsible for: the kit content itself (it lives in each source, for example github.com/Zejnilovic/agentic-defaults), and running anything from a source: agd only copies files.

## Tech stack

- Bash 3.2-compatible shell script (macOS `/bin/bash`, Linux bash, Git Bash on Windows), git and POSIX tools only. Windows is experimental, and the docs say so: its tests pass in Git Bash, but those that need a terminal or folders without write permission are skipped there, so agd's questions are untested on Windows.
- Go, standard library only, for the Windows launcher in `launcher/`.
- Python 3 `unittest` for the tests, no third-party packages.
- MkDocs (`docs/requirements.txt`) for the documentation site.
- GitHub Actions for CI, docs and releases; Homebrew tap `Zejnilovic/homebrew-tap`; GitHub Action `Zejnilovic/agd-action`, which pins an agd release.

## Structure

- `bin/agd`: the whole tool. Usage comment at the top is also `agd --help` (printed by `usage()`).
- `install.sh`: installs or updates `bin/agd` from a GitHub release into a folder on `PATH`.
- `install.ps1`: installs or updates the Windows zip for PowerShell and CMD. It finds the version by the zip's name in the latest release's `SHA256SUMS`, so that name pattern matters, and uses no GitHub API, whose rate limit a company network shares.
- `launcher/`: `agd.exe`, for PowerShell, CMD and the WinGet package (#20, not submitted yet, so the docs don't offer it), since WinGet takes only an `.exe`. It runs `agd.sh`, a copy of `bin/agd` next to it, with Git for Windows' bash, and holds no agd logic. `scripts/windows_zips.sh` packs both for a release. `*_windows_test.go` runs it with a real Git Bash.
- `tests/test_agd.py`: all tests of the scripts: version and release scripts, `install.sh`, then one class per agd command area (`AgdInitTest`, `AgdUpdateTest`, ...), built on `AgdCase`.
- `scripts/`: `bump.sh` (start a version), `release.sh` (date the changelog entry, write notes), `formula.sh` (print the Homebrew formula), `windows_zips.sh` (build `agd-<version>-windows-<x64|arm64>.zip`, with Go and zip), `winget.sh` (write the WinGet manifests from a release's `SHA256SUMS`), `action_pin.sh` (move a checkout of `Zejnilovic/agd-action` to a new agd: `agd-release` and an unreleased changelog entry raised by the agd release's level; exits 3 on an agd major, which the Release workflow skips with a warning), `close_issues.py` (close and comment on the issues a release's notes name, in Python because it reads `gh`'s JSON; the same script as in agentic-defaults and agentic-home, apart from its `HOW_TO_GET_IT` line). Run by the maintainer and the Release workflow.
- `docs/`, `mkdocs.yml`: the site for people. `docs/reference/commands.md` and `docs/reference/files.md` describe commands and files. A page includes a repository file with `--8<-- "<path from the root>"` (`pymdownx.snippets`; a missing path fails the build).
- `.github/workflows/`: `check.yml` (syntax and tests on Linux and macOS, the `Agd*Test` classes and `InstallTest` in Git Bash on Windows, and the launcher's tests on Windows x64 and ARM, with `winget validate` on made-up manifests), `winget.yml` (installs and removes a released agd with its WinGet manifests, and submits them on request; `release.yml` calls it only once the package is in winget-pkgs), `docs.yml` (site), `release.yml` (release; attests `agd`, the archive, the Windows zips and `SHA256SUMS` with `actions/attest`, which needs `id-token: write` and `attestations: write` on the release job only, and runs `gh attestation verify` on the downloaded `agd` on every OS; it also pushes the new pin to `Zejnilovic/agd-action` with the `AGD_ACTION_TOKEN` secret and starts that repository's Release workflow), `agd-update.yml` (weekly `uses: Zejnilovic/agd-action@v1`, which pins an agd release, runs `agd update` and opens a pull request, committed through the GraphQL API so GitHub signs it; the update logic and its tests live in agd-action; `docs/guides/automatic-updates.md` includes the file, so keep it copyable by any project).
- `.claude/`, `.local_context/`, `AGENTS.md`, `CLAUDE.md`, `.agd.lock`: this repository's own agentic setup, installed by agd from agentic-defaults.

## How it fits together

```mermaid
flowchart LR
  src[(source repo:<br/>kit/, packs.txt, v* tags)] -->|git clone/fetch| cache[(bare clone in<br/>AGD_CACHE)]
  cache -->|copy files of chosen packs| proj[project files]
  proj --- lock[.agd.lock]
  ignore[.agd-ignore] -.skips paths.-> proj
```

`agd` keeps a bare clone of each source in the cache (`AGD_CACHE`, default `${XDG_CACHE_HOME:-~/.cache}/agd`), named after its URL, and reads releases from `v<x.y.z>` tags. It copies the files of the chosen packs into the project and records each file's installed git blob in `.agd.lock`. Updates compare project file, installed blob and new kit file to decide whether to update, keep, or leave a changed file alone.

## Domain

- Kit: what agd installs in a project: instructions, agents, skills, hooks.
- Source (kit source): a git repository holding a kit, with `kit/` (or the `root` named in `packs.txt`), `packs.txt` and release tags. Several sources can be installed in one project; a pack names another source's pack as `<source>:<pack>`.
- Pack: a named set of kit paths in `packs.txt`, with `requires` on other packs. `min-agd` names the oldest agd that can install the source.
- Project parts: what updates keep in a kit file: an agent's `model:` and `tools:` front-matter lines, and a closing `## This project` section of a Markdown file (`part()` and `compose()` in `bin/agd`).
- Taken: a project file already at a kit path; agd leaves it and doesn't install that file. In a kit folder with a `SKILL.md` that agd manages no file of, it installs none of the folder (`taken_skills`), so a project's skill and a kit's don't mix. Ignored files don't count, and a folder with a locked file stays file by file, so older installs keep updating.
- Home rules: what changes when the target folder is `$HOME` (`at_home`). Other default source, installs only under `.claude/`, with plain ASCII names and never `.claude/settings*` (`home_allows`), and no `adopt`. A home kit is any kit that fits, once `.agd-ignore` applies; `packs.txt` has no marker for it. `docs/guides/home.md` has the reasons.

## Contracts

- Where a plain update goes (`newest`): a pinned source (`pinned`, set by `agd pin`) and a commit install that the latest release doesn't have (`against_release` is `has` or `apart`, by `git merge-base --is-ancestor` against the tag's commit) stay; otherwise the latest release. `status`, `diff` and `merge` use the same rule, and `status --check` doesn't count those as due, so agd-action leaves them. `write_lock` keeps the lock's `pin` lines unless `$tmp/lock.pins` exists, and drops a pin whose source is gone.
- `--latest` (`tip_commit`): the newest commit on the source's default branch, recorded as a commit install, so it needs no new lock line and no tracking state. `refresh` doesn't move a bare clone's `HEAD`, so `tip_commit` asks the source with `git ls-remote --symref`, unless `--offline`, to follow a renamed default branch. Not supporting the skills.sh layout (`skills/<name>/`) is a decision: such repositories get rewritten as sources (`docs/guides/from-skills-sh.md`).
- `.agd.lock`: line format `agd-lock 1`, then `source <name> <url> <version>`, `commit <source> <sha>` (the commit behind an installed release's tag, none for a commit install), `pin <source>` (since 0.5.3; older agd drops it on rewrite), `pack <source> <pack>`, `file <source> <path> <blob>` lines. Written only by `write_lock()`. Readers pick lines by their first word, so older agd reads newer lines and drops them on rewrite.
- `.agd-ignore` (and the older `.agentic-defaults-ignore`): paths agd must not install or update.
- `agd verify`'s problem lines (`problem()`), `<error|warning> <kind> <path>[:<line>] <message>`, which agd-action turns into annotations.
- Source layout and `packs.txt` syntax.
- The release file names `agd`, `SHA256SUMS`, `agd-<version>.tar.gz`, `agd-<version>-windows-<x64|arm64>.zip`, and the `install.sh` and `install.ps1` URLs, which users copy into scripts.

Changing any of these needs a major version (see AGENTS.md "Contracts").

## Running it

Commands are in AGENTS.md "This project". The tests need only git, bash and Python 3; nothing reaches the network.

## Conventions

- State in `bin/agd` lives in temporary files under `$tmp` (removed on exit) and line-based lists read with `awk`, never arrays.
- Each `cmd_<name>()` function implements one command; the dispatch `case` is at the end of the script.
- Errors go through `die()`, which exits 2.
- Messages that name a command to run use `$agd`, which is `agd --home` in the home folder.
- Tests run the script as a subprocess against temporary source repositories and projects, with `GIT_CONFIG_GLOBAL=/dev/null`; GitHub URLs are faked with `url.<path>.insteadOf`.

## Invariants and gotchas

- `at_home` compares `$HOME` and the target folder with `pwd -P`, so `--home`, `-C ~` and `cd ~` all count; `--home` only sets `dir`. `init` and `add` call `stop_outside_home_kit` before writing. `update` doesn't stop for them, so a release that adds such a file doesn't block the rest: `examine` emits `outside` instead, and `status` and `update` print `skipped`. `home_allows` ignores case, since a case-insensitive disk would treat `.claude/SETTINGS.JSON` as `settings.json`. Paths already in the lock pass both, so installs from before these rules keep updating. Tests get a temporary `HOME` from `AgdCase.setUp`, since `status` reads the home folder (`home_copies`).
- `cmd_update` plans every source before it writes: anything that can fail or reach the network goes in the first loop (`$tmp/u.plan`, `$tmp/u.<n>.*`), and the second loop writes files and then the lock with INT, TERM and HUP ignored. `cmd_init` (`$tmp/plan`) and `cmd_add` (`$tmp/writes`) do the same, and all three call `check_writable` first. Files changed without the lock look like the project's edits to the next update. `examine` therefore can't see earlier sources' writes on disk: it adds what each source adds and removes to `$tmp/planned`, which `will_exist` reads, in `status` too.
- `runs_note` marks files that can run something in `status` and `update` lines, from the path, the mode, a first line starting with `#!`, or `hooks:` in the front matter. The mode alone misses agentic-defaults' scripts, which are 100644 and run with `bash <script>`. The mark follows the path, so the first word and the path stay readable by scripts.
- `kit_blobs` refuses a path with a `.`, `..` or `.git` folder for every install, since a git host other than GitHub can serve such trees. Tests build them with `git mktree` (`AgdUnsafePathTest`).
- `advise` prints git advice only inside a git work tree. Tests' projects aren't git repositories unless a test makes them one.
- The `kit-authoring` skill lives in Zejnilovic/agentic-home, not here, so an agd release is not a skill release.
- `.gitattributes` export-ignores the agentic setup, so the release archive (`git archive` in `release.yml`) holds agd only. `ReleaseTest.test_archive_leaves_out_the_agentic_setup` checks it.
- `VERSION` and `version=` in `bin/agd` must match (`VersionTest`).
- `agd feedback` never posts: it runs `gh issue create --web` or prints a link, because notes may hold private code. It finds the owner by matching lock paths in the note's text (`cmd_feedback`); without a note, `ask_feedback` turns terminal answers into one in `$tmp`, picking files with fzf when `command -v fzf` finds it. Its tests write `.agd.lock` themselves.
- `agd init` without `--with` asks which packs only when stdin is a terminal and `--yes` is not given (`pick_packs`, fzf when `command -v fzf` finds it, else numbers or names); otherwise it installs every pack, so scripts and the tests' plain `agd()` runs never see the question. Tests that use a terminal (`agd_answering`, a pty) and fzf mix in `WithoutGhAndFzf`, which hides `gh` and `fzf` behind a `PATH` of symlinks; `fake_fzf` adds a fake one.
- Tab completion: `agd completion bash|zsh` prints a script that calls the hidden `agd __complete <words> <word at the cursor>` (`cmd_complete`), which prints candidates, or `:dirs`/`:files` for the shell to complete paths. `__complete` skips the option parser and writes nothing, not even to the cache: releases come from `git ls-remote` (`live_releases`, killed after 3 seconds, skipped with `--offline`) plus the cache, and it offers no packs of a source that isn't installed, since those need a fetch. bash splits words at `:` and `=`, so the bash script splits `COMP_LINE` itself and trims candidates. The Homebrew formula installs both scripts (`generate_completions_from_executable`).
- `load()` is `read_release()` plus the `min-agd` stop; `agd show` uses `read_release()` alone, so it can show a kit that needs a newer agd. `show` prints text a stranger wrote before anyone trusts the kit, so its output goes through `tr` to drop control characters.
- `read_release()` and `agd check` (`cmd_check`) share `kit_blobs`, `parse_packs`, `packs_root` and `assign_files`, so check accepts exactly what installs read. `parse_packs` also prints `at <line> <pack>`, `problem <line> <error|warning> <text>` and a line number after each `entry`, for check; every reader of a parsed `.packs` file must select lines by their first word. `assign_files ... all` lists every pack that matches a file (check's two-packs test); installs take the first. Check reads the working tree with `git ls-files -co --exclude-standard`, and skips the "in no pack" warning under `root .`. `cmd_init` stops when the wanted packs have no files at all, and check's "no pack lists a file" error matches it; files that are all ignored or taken still install, and a pack with no files of its own is fine when it requires one that has some.
- `agd verify` (`cmd_verify`) checks each lock `file` line against the source's tree at the lock's `commit` line (the tag's when there is none, the sha for a commit install), not the tag, so a moved tag doesn't stop it; it fetches that commit when the cache lacks it. The kit check uses the same `part kit` as `status`; the line it reports is the first `diff` line between the source's file `compose`d with the project's parts and the project's file. `--base` reads files with `git show <base>:./<path>`, so the project may sit in a subfolder of the repository; a file absent at the base is compared with the kit's section. `cmd_update` leaves an edited or deleted file's `file` line at the older blob while the `source` line moves on, so a `lock` error blames a hand edit only when the cache doesn't have the blob at all. A file that `.agd-ignore` lists is skipped by every check, so `--base` reports a changed ignore file. The `tools` check compares sets (`tool_set`), not text, so reordering or switching to a YAML list is no change, and tells a missing `tools:` line from an empty one. `--strict` only turns the `--base` warnings into errors, so it needs `--base`, and an empty `--base` is an error. agd-action (`scripts/verify.sh`) therefore passes both only when it has a base, and leaves both out on runs without one, such as pushes.
- `agd uninstall` (`cmd_uninstall`) counts a file as unchanged only when its `git hash-object` equals the lock's blob, so it needs no cache or network. `remove` and `source remove` use `untouched()` instead, which also treats any project part as a change, so they always keep a file with a `## This project` section, such as `AGENTS.md`. Uninstall's terminal tests type one answer line per changed file, then one for the final question.
- An edit is a difference in `part kit` (`parts_awk`), which drops CRs, spaces and tabs at line ends and trailing blank lines, so editors' save-time cleanup doesn't count. Only `kit` and `plain` (the section, for `verify --base`) strip line-end spaces: `body` and the project's parts are written back to files. A byte order mark still counts.
- Read the lock through `lock_path`, never `$project/$lock_file`, which only existence checks, writes and `rm` use: a Windows checkout can give it CRLF line endings, and `lock_path` then hands out a copy without CRs. Ignore files go through `ignore_lines`, which drops CRs, line-end spaces, comments and blank lines.
- The launcher writes its own command line (`commandLine`), because Git Bash parses one by Cygwin's rules, not those Go's `os/exec` quotes for: every argument is quoted, with `\` and `"` escaped, or `*`, `~`, `{a,b}` and `@1.0.0` would be expanded.
- The launcher's script is `agd.sh`, not `agd`, because PowerShell may find a plain `agd` before `agd.exe` when WinGet puts the folder itself on `PATH`, as it does when it can't make a link.
- The kit text above "## This project" in `AGENTS.md` mentions `` `## This project` `` inline; split on the heading line, not the first match.
