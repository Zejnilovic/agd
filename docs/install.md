# Install agd

agd is one bash script. It needs bash 3.2 or newer and git: macOS and Linux have both, and on Windows, Git Bash does. [Windows support is experimental](#windows). Choose one way to install it.

=== "Homebrew"

    On macOS or Linux:

    ```bash
    brew install zejnilovic/tap/agd
    ```

    Update it with `brew upgrade agd`.

=== "Install script"

    On macOS, Linux, WSL or Git Bash ([experimental](#windows)):

    ```bash
    curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash
    ```

    It puts the latest release in `~/.local/bin`, and tells you when that folder isn't on your `PATH`. Run it again to update. [What it does](#the-install-script).

=== "PowerShell"

    On Windows, for PowerShell and CMD ([experimental](#powershell-and-cmd)), with Git for Windows installed:

    ```powershell
    irm https://raw.githubusercontent.com/Zejnilovic/agd/main/install.ps1 | iex
    ```

    Run it again to update. [What it does](#powershell-and-cmd).

=== "By hand"

    Download the script from the latest release, into a folder on your `PATH`, and make it executable:

    ```bash
    curl -fLo ~/.local/bin/agd https://github.com/Zejnilovic/agd/releases/latest/download/agd
    chmod +x ~/.local/bin/agd
    ```

    To update, download it again. Each release also has the archive `agd-<version>.tar.gz`, with the script in `bin/agd`, and [checksums](#check-a-download).

=== "From a clone"

    To try the latest changes, or to work on agd:

    ```bash
    git clone https://github.com/Zejnilovic/agd.git ~/src/agd
    ln -s ~/src/agd/bin/agd ~/.local/bin/agd
    ```

    `main` is the next release in progress. To run a release instead, check out its tag, for example `git -C ~/src/agd checkout v0.1.1`.

Then check that it runs:

```bash
agd --version
```

## Put agd on your PATH

The install script and the steps by hand use `~/.local/bin`, which many Linux systems already have on the `PATH`. If yours doesn't, add this line to your shell's profile (`~/.zshrc` for zsh, the default on macOS; `~/.bashrc` for bash and Git Bash), then open a new terminal:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

## Tab completion

Tab completes agd's commands, options, packs, installed paths and releases. Homebrew sets it up for you, when your shell loads Homebrew's completions. Otherwise, add a line to your shell's profile, then open a new terminal:

=== "zsh"

    In `~/.zshrc`, after `compinit` runs (frameworks such as Oh My Zsh run it):

    ```bash
    source <(agd completion zsh)
    ```

    Without a framework, run `compinit` first: `autoload -Uz compinit && compinit`.

=== "bash"

    In `~/.bashrc` (on macOS, `~/.bash_profile`):

    ```bash
    source <(agd completion bash)
    ```

## The install script

[`install.sh`](https://github.com/Zejnilovic/agd/blob/main/install.sh) is short, and you can read it before you run it:

```bash
curl -fsSLO https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh
less install.sh
bash install.sh
```

It finds the newest release tag with `git ls-remote`, downloads that release with a shallow `git clone`, checks that its `bin/agd` runs and reports the release's version, and copies it into place. It doesn't use `sudo`, and doesn't change your shell's profile.

| Option | Does |
|---|---|
| `--version <x.y.z>` | Installs that release instead of the latest, for example to pin agd in CI. |
| `--dir <folder>` | Installs into `<folder>`. The default is `$AGD_INSTALL_DIR`, or `~/.local/bin`. |

Pass options through the pipe with `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/Zejnilovic/agd/main/install.sh | bash -s -- --version 0.1.1 --dir /usr/local/bin
```

## Check a download

Each release lists the SHA-256 checksums of its files in `SHA256SUMS`. In the folder where you downloaded `agd`:

```bash
curl -fsSLO https://github.com/Zejnilovic/agd/releases/latest/download/SHA256SUMS
shasum -a 256 -c --ignore-missing SHA256SUMS
```

On Linux and in Git Bash, `sha256sum -c --ignore-missing SHA256SUMS` does the same.

A checksum shows the download isn't corrupt, not who built it. From 0.4.0 on, each release's `agd`, `agd-<version>.tar.gz` and `SHA256SUMS`, and the Windows zips from 0.6.0 on, also have a build provenance attestation: a signed record that this repository's Release workflow built them, from which commit. With the [GitHub CLI](https://cli.github.com), check the file you downloaded:

```bash
gh attestation verify agd --repo Zejnilovic/agd
```

On success it ends with `✓ Verification succeeded!` and names `.github/workflows/release.yml` as the build workflow. For any other file it exits with a non-zero code. The repository's [attestations](https://github.com/Zejnilovic/agd/attestations) list every release's, and GitHub's guide shows how to [verify artifact attestations](https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations/using-artifact-attestations-to-establish-provenance-for-builds#verifying-artifact-attestations-with-the-github-cli). `install.sh` doesn't run this check, since it can't count on `gh`; the Release workflow runs it on Linux, macOS and Windows for every release.

## Windows

!!! warning "Experimental"

    agd's tests run in Git Bash on every change, except those of its questions in a terminal, such as which packs to install, so something may still misbehave there. Commit your project before you run agd, review its changes with `git diff`, and [report what breaks](https://github.com/Zejnilovic/agd/issues). WSL is Linux, so this doesn't apply there.

Run agd in Git Bash, which comes with [Git for Windows](https://git-scm.com/download/win), or in WSL. Install it there with the install script, by hand, or from a clone. In Git Bash, add `~/.local/bin` to the `PATH` in `~/.bashrc` as [shown above](#put-agd-on-your-path).

### PowerShell and CMD

From 0.6.0 on, agd also runs from PowerShell and CMD, as part of the same experiment. You need [Git for Windows](https://git-scm.com/download/win), because agd runs in its Git Bash, but you don't open Git Bash yourself. In PowerShell, run:

```powershell
irm https://raw.githubusercontent.com/Zejnilovic/agd/main/install.ps1 | iex
```

[`install.ps1`](https://github.com/Zejnilovic/agd/blob/main/install.ps1) downloads the latest release's zip for your computer, x64 or ARM, checks it against the release's `SHA256SUMS`, unpacks it into `%LOCALAPPDATA%\Programs\agd`, and adds that folder to your `Path`. It needs no administrator rights. agd works at once in that PowerShell window; terminals that were already open need to be opened again. To update agd, run the same line again.

??? note "The whole script"

    ```powershell
    --8<-- "install.ps1"
    ```

To install it by hand instead, download `agd-<version>-windows-x64.zip`, or `-arm64.zip` for an ARM computer, from the [latest release](https://github.com/Zejnilovic/agd/releases/latest), unpack it into a folder of its own, and add that folder to your `Path`. Keep `agd.exe` and `agd.sh` together: the second is agd itself, and the first starts it.

`agd.exe` isn't signed, so Windows or a virus scanner may warn about it. [Check the download](#check-a-download) to see that this repository built it.

Then try it in a project you have committed:

```powershell
agd --version
agd init
```

agd's questions, such as which packs to install, are the part that no test covers on Windows. If something looks wrong, [report it](https://github.com/Zejnilovic/agd/issues) with what you ran, what you saw, and your terminal (PowerShell, CMD or Windows Terminal).

## Uninstall

Remove the script, and the cache of sources agd keeps:

```bash
rm ~/.local/bin/agd        # or: brew uninstall agd
rm -rf ~/.cache/agd
```

If you installed it for PowerShell and CMD, remove its folder in PowerShell, and the cache with it. Then take `%LOCALAPPDATA%\Programs\agd` out of your `Path`, under **Edit environment variables for your account** in Windows' settings:

```powershell
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\Programs\agd"
Remove-Item -Recurse -Force "$HOME\.cache\agd"
```

Projects keep the files agd installed. To stop managing them with agd too, delete the project's `.agd.lock`; its files are then plain project files.
