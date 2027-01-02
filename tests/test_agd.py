"""Behavior tests for bin/agd. Run: python3 -m unittest discover -s tests"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
AGD = REPO / "bin/agd"
INSTALL = REPO / "install.sh"
sys.path.insert(0, str(REPO / "scripts"))
from close_issues import marker_problems  # noqa: E402
# macOS ships bash 3.2 as /bin/bash; agd must keep working with it.
BASH = "/bin/bash" if sys.platform == "darwin" else shutil.which("bash") or "bash"
WINDOWS = sys.platform == "win32"
# Tests that take away write permission need a user and a system that respect it.
CAN_DENY_WRITING = hasattr(os, "geteuid") and os.geteuid() != 0

if WINDOWS:
    # Git Bash reads C:/x, not C:\x, and a kit's files end their lines with LF.
    _windows_text = pathlib.WindowsPath.__str__
    pathlib.WindowsPath.__str__ = lambda self: _windows_text(self).replace("\\", "/")
    pathlib.WindowsPath.write_text = lambda self, text: self.write_bytes(text.encode())
    _temp = str(pathlib.Path(tempfile.gettempdir()))
    _temp_in_bash = subprocess.run([BASH, "-c", "pwd"], cwd=_temp, capture_output=True, text=True).stdout.strip()


def paths(text):
    """Text from Git Bash with its names for the tests' folders, such as /tmp/x, as Python names them: C:/Users/me/Temp/x."""
    return text.replace(_temp_in_bash + "/", _temp + "/") if WINDOWS else text


def run_bash(args, **kwargs):
    result = subprocess.run(args, **kwargs)
    result.stdout, result.stderr = paths(result.stdout), paths(result.stderr)
    return result


GIT_ENV = {
    **os.environ,
    # Ignore the user's and the system's git settings, such as signed tags.
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, env=GIT_ENV, capture_output=True, text=True)


def write(root, rel, text="x\n"):
    path = pathlib.Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_DIR/log"
case "$1 $2" in
  "issue view") cat "$GH_DIR/$3.json" 2>/dev/null || { echo "no issue $3" >&2; exit 1; } ;;
  "issue comment") [ -f "$GH_DIR/fail-comment-$3" ] && exit 1; cat > "$GH_DIR/comment-$3.md" ;;
esac
"""


class CloseIssuesTest(unittest.TestCase):
    """scripts/close_issues.py, against a fake gh that logs its calls."""

    RELEASE_LINK = "https://github.com/example/kit/releases/tag/v1.2.0)"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self._tmp.name)
        write(self.dir, "bin/gh", FAKE_GH)
        (self.dir / "bin/gh").chmod(0o755)

    def tearDown(self):
        self._tmp.cleanup()

    def issue(self, number, state="OPEN", comments=(), kind="issues"):
        write(self.dir, f"{number}.json", json.dumps({
            "state": state, "url": f"https://github.com/example/kit/{kind}/{number}",
            "comments": [{"body": body} for body in comments]}))

    def close(self, notes, *args):
        write(self.dir, "notes.md", notes)
        env = {**GIT_ENV, "GH_DIR": str(self.dir), "PATH": f"{self.dir}/bin{os.pathsep}{os.environ['PATH']}"}
        env.pop("GITHUB_REPOSITORY", None)
        return subprocess.run(["python3", str(REPO / "scripts/close_issues.py"), "--repo", "example/kit",
                               "--version", "1.2.0", "--notes", str(self.dir / "notes.md"), *args],
                              env=env, capture_output=True, text=True)

    def log(self):
        path = self.dir / "log"
        return path.read_text().splitlines() if path.exists() else []

    def writes(self):
        return [" ".join(line.split()[:3]) for line in self.log() if not line.startswith("issue view")]

    def test_closes_fixed_issues_and_comments_on_referenced_ones(self):
        for number in (11, 12, 20):
            self.issue(number)
        result = self.close("- First change. (ref #20, ref #11, #12)\n- Second, see #99. (#12)\n- Third.\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.writes(), ["issue comment 11", "issue comment 12", "issue close 12", "issue comment 20"])
        fixed = (self.dir / "comment-12.md").read_text()
        self.assertIn(f"Fixed in [1.2.0]({self.RELEASE_LINK}", fixed)
        self.assertIn("brew upgrade agd", fixed)
        self.assertIn("- First change.\n", fixed)
        self.assertIn("- Second, see #99.\n", fixed)
        self.assertNotIn("Third", fixed)
        self.assertNotIn("(ref #20", fixed)
        related = (self.dir / "comment-20.md").read_text()
        self.assertIn(f"[1.2.0]({self.RELEASE_LINK}", related)
        self.assertIn("doesn't close this issue", related)
        self.assertIn("- First change.\n", related)
        self.assertNotIn("Second", related)

    def test_fix_wins_when_an_issue_is_also_referenced(self):
        self.issue(12)
        result = self.close("- First. (ref #12)\n- Second. (#12)\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.writes(), ["issue comment 12", "issue close 12"])
        self.assertIn("- First.\n", (self.dir / "comment-12.md").read_text())

    def test_running_again_changes_nothing(self):
        done = f"Fixed in [1.2.0]({self.RELEASE_LINK}."
        self.issue(12, "CLOSED", [done])
        self.issue(20, "OPEN", [done])
        result = self.close("- First. (ref #20, #12)\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.writes(), [])

    def test_comment_about_another_release_does_not_count(self):
        self.issue(20, "OPEN", ["See [1.2.01](https://github.com/example/kit/releases/tag/v1.2.01)."])
        self.close("- First. (ref #20)\n")
        self.assertEqual(self.writes(), ["issue comment 20"])

    def test_finishes_an_issue_that_was_commented_but_not_closed(self):
        self.issue(12, "OPEN", [f"Fixed in [1.2.0]({self.RELEASE_LINK}."])
        self.close("- First. (#12)\n")
        self.assertEqual(self.writes(), ["issue close 12"])

    def test_issue_closed_by_hand_still_gets_the_comment(self):
        self.issue(12, "CLOSED")
        self.close("- First. (#12)\n")
        self.assertEqual(self.writes(), ["issue comment 12"])

    def test_dry_run_writes_nothing_and_says_what_it_would_do(self):
        self.issue(12)
        self.issue(20)
        result = self.close("- First. (ref #20, #12)\n", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.writes(), [])
        self.assertIn("would close #12", result.stdout)
        self.assertIn("would comment on #20", result.stdout)

    def test_bad_number_is_reported_and_the_rest_still_runs(self):
        self.issue(13, kind="pull")
        self.issue(20)
        result = self.close("- First. (#12, #13, ref #20)\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("#12", result.stdout)
        self.assertIn("#13", result.stdout)
        self.assertEqual(self.writes(), ["issue comment 20"])

    def test_failed_comment_leaves_the_issue_open(self):
        self.issue(12)
        write(self.dir, "fail-comment-12", "")
        result = self.close("- First. (#12)\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.writes(), ["issue comment 12"])

    def test_malformed_marker_stops_before_anything_is_written(self):
        self.issue(12)
        result = self.close("- First. (#12)\n- Second. (part of #20)\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("#20", result.stdout)
        self.assertEqual(self.log(), [])

    def test_marker_on_a_continuation_line_counts(self):
        self.issue(12)
        self.close("- First line\n  and the second. (#12)\n")
        self.assertEqual(self.writes(), ["issue comment 12", "issue close 12"])
        self.assertIn("- First line and the second.\n", (self.dir / "comment-12.md").read_text())

    def test_no_markers_means_no_calls(self):
        result = self.close("- First.\n- Second, see #99.\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.log(), [])


class MarkerRuleTest(unittest.TestCase):
    """The changelog's issue markers, which close_issues.py acts on after a release."""

    def test_good_bullets_have_no_problems(self):
        for notes in ("- A change. (#12)\n", "- A change. (ref #20, ref #11, #12)\n", "- A change, see #99.\n",
                      "- A long change\n  on two lines. (#12)\n", "- A change.\n"):
            self.assertEqual(marker_problems(notes), [], notes)

    def test_bad_markers_and_closing_words_are_problems(self):
        for notes in ("- A change. (part of #20)\n", "- A change. (refs #20)\n", "- A change. (#20 #21)\n",
                      "- This closes #12 for good.\n", "- Fixes #12.\n", "- Long\n  and resolved #12 here.\n",
                      "- A change (#12).\n", "- A change (#12) (#13)\n", "- A change (ref #12) (#13).\n"):
            self.assertEqual(len(marker_problems(notes)), 1, notes)

    def test_the_unreleased_changelog_entry_has_no_problems(self):
        changelog = (REPO / "CHANGELOG.md").read_text()
        entry = re.search(r"^## \S+ \(unreleased\)\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
        self.assertEqual(marker_problems(entry.group(1)) if entry else [], [])


class VersionTest(unittest.TestCase):
    """bin/agd's version line and scripts/bump.sh."""

    def test_version_line_matches_version_file(self):
        version = (REPO / "VERSION").read_text().strip()
        self.assertIn(f"\nversion={version}\n", AGD.read_text())

    def test_script_has_no_syntax_errors(self):
        result = run_bash([BASH, "-n", str(AGD)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bump_sets_version_line_and_changelog(self):
        with tempfile.TemporaryDirectory() as root:
            for rel in ("VERSION", "bin/agd", "CHANGELOG.md", "scripts/bump.sh"):
                write(root, rel, (REPO / rel).read_text())
            current = (REPO / "VERSION").read_text().strip()
            major, minor, patch = (int(part) for part in current.split("."))
            new = f"{major}.{minor + 1}.0"
            result = run(["bash", "scripts/bump.sh", new], root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(pathlib.Path(root, "VERSION").read_text(), new + "\n")
            self.assertIn(f"\nversion={new}\n", pathlib.Path(root, "bin/agd").read_text())
            self.assertIn(f"## {new} (unreleased)", pathlib.Path(root, "CHANGELOG.md").read_text())
            self.assertNotEqual(run(["bash", "scripts/bump.sh", current], root).returncode, 0)


class ReleaseTest(unittest.TestCase):
    """scripts/release.sh, scripts/formula.sh, scripts/windows_zips.sh and scripts/winget.sh, which the workflows run."""

    CHANGELOG = "# Changelog\n\nWhat changed.\n\n## 0.1.0 (unreleased)\n\n- First release.\n- Fast.\n"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        write(self.root, "scripts/release.sh", (REPO / "scripts/release.sh").read_text())
        write(self.root, "VERSION", "0.1.0\n")
        write(self.root, "CHANGELOG.md", self.CHANGELOG)

    def tearDown(self):
        self._tmp.cleanup()

    def release(self):
        return run(["bash", "scripts/release.sh", "--date", "2026-02-02", "--notes", "notes.md"], self.root)

    def read(self, rel):
        return pathlib.Path(self.root, rel).read_text()

    def test_release_dates_the_entry_and_writes_its_notes(self):
        result = self.release()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0.1.0")
        self.assertIn("\n## 0.1.0 (2026-02-02)\n", self.read("CHANGELOG.md"))
        self.assertNotIn("unreleased", self.read("CHANGELOG.md"))
        self.assertEqual(self.read("notes.md"), "- First release.\n- Fast.\n")

    def test_release_refuses_an_entry_with_a_todo_or_no_entry(self):
        for changelog in (self.CHANGELOG.replace("- Fast.", "- TODO: describe the change"),
                          self.CHANGELOG.replace("## 0.1.0 (unreleased)", "## 0.0.9 (2026-01-01)")):
            write(self.root, "CHANGELOG.md", changelog)
            result = self.release()
            self.assertNotEqual(result.returncode, 0, changelog)
            self.assertIn("0.1.0", result.stderr)
            self.assertEqual(self.read("CHANGELOG.md"), changelog)
            self.assertFalse(pathlib.Path(self.root, "notes.md").exists())

    def test_formula_installs_the_release_archive(self):
        result = run(["bash", str(REPO / "scripts/formula.sh"), "0.1.0", "ab" * 32], self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        formula = result.stdout
        for expected in ("class Agd < Formula",
                         'url "https://github.com/Zejnilovic/agd/releases/download/v0.1.0/agd-0.1.0.tar.gz"',
                         f'sha256 "{"ab" * 32}"', 'license "MIT"', 'bin.install "bin/agd"',
                         'generate_completions_from_executable(bin/"agd", "completion", shells: [:bash, :zsh])',
                         "agd --version"):
            self.assertIn(expected, formula)
        if shutil.which("ruby"):
            write(self.root, "agd.rb", formula)
            check = run(["ruby", "-c", "agd.rb"], self.root)
            self.assertEqual(check.returncode, 0, check.stderr)

    @unittest.skipUnless(shutil.which("go") and shutil.which("zip"), "needs go and zip")
    def test_windows_zips_hold_the_launcher_and_the_script(self):
        result = run(["bash", str(REPO / "scripts/windows_zips.sh"), "0.1.0", self.root], self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        for arch, machine in {"x64": 0x8664, "arm64": 0xAA64}.items():
            with self.subTest(arch), zipfile.ZipFile(pathlib.Path(self.root, f"agd-0.1.0-windows-{arch}.zip")) as archive:
                self.assertEqual(sorted(archive.namelist()), ["LICENSE", "agd.exe", "agd.sh"])
                self.assertEqual(archive.read("agd.sh"), AGD.read_bytes())
                exe = archive.read("agd.exe")
                header = int.from_bytes(exe[0x3C:0x40], "little")
                self.assertEqual(exe[header:header + 4], b"PE\0\0")
                self.assertEqual(int.from_bytes(exe[header + 4:header + 6], "little"), machine)

    def winget(self, sums):
        write(self.root, "SHA256SUMS", sums)
        return run(["bash", str(REPO / "scripts/winget.sh"), "0.1.0", "SHA256SUMS", "manifests"], self.root)

    def test_winget_manifests_name_the_zips_and_warn(self):
        sums = {"agd-0.1.0.tar.gz": "0a" * 32, "agd": "1b" * 32, "agd-0.1.0-windows-x64.zip": "ab" * 32,
                "agd-0.1.0-windows-arm64.zip": "cd" * 32}
        result = self.winget("".join(f"{value}  {name}\n" for name, value in sums.items()))
        self.assertEqual(result.returncode, 0, result.stderr)
        names = ["Zejnilovic.agd.installer.yaml", "Zejnilovic.agd.locale.en-US.yaml", "Zejnilovic.agd.yaml"]
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "manifests"))), names)
        for name in names:
            text = self.read(f"manifests/{name}")
            self.assertIn("\nPackageIdentifier: Zejnilovic.agd\nPackageVersion: 0.1.0\n", text)
        installer, locale = (self.read(f"manifests/{name}") for name in names[:2])
        for arch in ("x64", "arm64"):
            zip_name = f"agd-0.1.0-windows-{arch}.zip"
            self.assertIn(f"- Architecture: {arch}\n"
                          f"  InstallerUrl: https://github.com/Zejnilovic/agd/releases/download/v0.1.0/{zip_name}\n"
                          f"  InstallerSha256: {sums[zip_name].upper()}\n", installer)
        self.assertIn("- PackageIdentifier: Git.Git\n", installer)
        self.assertRegex(locale, r"\nShortDescription: .*experimental")
        self.assertRegex(locale, r"\nInstallationNotes: .*\n.*experimental")

    def test_winget_manifests_need_the_checksum_of_both_zips(self):
        result = self.winget("ab" * 32 + "  agd-0.1.0-windows-x64.zip\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("agd-0.1.0-windows-arm64.zip", result.stderr)
        self.assertFalse(pathlib.Path(self.root, "manifests").exists())

    def test_archive_leaves_out_the_agentic_setup(self):
        # The Release workflow builds the archive with git archive; .gitattributes decides what it holds.
        shutil.copy(REPO / ".gitattributes", self.root)
        setup = (".agd.lock", "AGENTS.md", "CLAUDE.md", "CONTEXT.md", "bin/CONTEXT.md",
                 ".claude/agents/developer.md", ".local_context/README.md")
        kept = ("bin/agd", "README.md", "LICENSE", "docs/index.md")
        for rel in setup + kept:
            write(self.root, rel)
        for args in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-qm", "release"]):
            self.assertEqual(run(args, self.root).returncode, 0)
        archive = run(["git", "archive", "--format=tar", "--prefix=agd-0.1.0/", "-o", "agd.tar", "HEAD"], self.root)
        self.assertEqual(archive.returncode, 0, archive.stderr)
        listed = run(["tar", "tf", "agd.tar"], self.root).stdout.split()
        for rel in kept:
            self.assertIn("agd-0.1.0/" + rel, listed)
        for rel in setup:
            self.assertNotIn("agd-0.1.0/" + rel, listed)

    def test_scripts_keep_lf_line_endings_in_every_clone(self):
        scripts = ["bin/agd", "install.sh", *(f"scripts/{path.name}" for path in (REPO / "scripts").glob("*.sh"))]
        eol = run(["git", "check-attr", "eol", *scripts], REPO).stdout.splitlines()
        self.assertEqual(eol, [f"{script}: eol: lf" for script in scripts])


class ActionPinTest(unittest.TestCase):
    """scripts/action_pin.sh, which the Release workflow runs on a clone of Zejnilovic/agd-action."""

    HEAD = "# Changelog\n\nWhat changed in agd-action.\n\n"
    RELEASED = "## 1.0.0 (2026-11-20)\n\n- The first release.\n"
    SUM = "ab" * 32

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.action = pathlib.Path(self._tmp.name)
        self.pin_file = self.action / "agd-release"
        self.changelog = self.action / "CHANGELOG.md"
        self.pin_file.write_text("version 0.5.2\nsha256 " + "cd" * 32 + "\n")
        self.changelog.write_text(self.HEAD + self.RELEASED)

    def tearDown(self):
        self._tmp.cleanup()

    def pin(self, version):
        return run(["bash", str(REPO / "scripts/action_pin.sh"), str(self.action), version, self.SUM], self.action)

    def bullet(self, version):
        return f"- Runs [agd {version}](https://github.com/Zejnilovic/agd/releases/tag/v{version})."

    def test_an_agd_patch_is_an_action_patch(self):
        result = self.pin("0.5.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "1.0.1")
        self.assertEqual(self.pin_file.read_text(), f"version 0.5.3\nsha256 {self.SUM}\n")
        self.assertEqual(self.changelog.read_text(),
                         self.HEAD + f"## 1.0.1 (unreleased)\n\n{self.bullet('0.5.3')}\n\n" + self.RELEASED)

    def test_an_agd_minor_is_an_action_minor(self):
        result = self.pin("0.6.0")
        self.assertEqual(result.stdout.strip(), "1.1.0")
        self.assertIn("## 1.1.0 (unreleased)\n\n" + self.bullet("0.6.0"), self.changelog.read_text())

    def test_an_agd_major_changes_nothing_and_exits_3(self):
        result = self.pin("1.0.0")
        self.assertEqual(result.returncode, 3)
        self.assertIn("agd 1.0.0 is a new major version", result.stderr)
        self.assertIn("0.5.2", self.pin_file.read_text())
        self.assertEqual(self.changelog.read_text(), self.HEAD + self.RELEASED)

    def test_an_unreleased_entry_keeps_its_bullets_and_rises_to_the_level(self):
        self.changelog.write_text(self.HEAD + "## 1.0.1 (unreleased)\n\n- A README fix.\n\n" + self.RELEASED)
        result = self.pin("0.6.0")
        self.assertEqual(result.stdout.strip(), "1.1.0")
        self.assertEqual(self.changelog.read_text(), self.HEAD + "## 1.1.0 (unreleased)\n\n"
                         + self.bullet("0.6.0") + "\n- A README fix.\n\n" + self.RELEASED)

    def test_a_higher_unreleased_version_stays(self):
        self.changelog.write_text(self.HEAD + "## 1.1.0 (unreleased)\n\n- New input.\n\n" + self.RELEASED)
        self.assertEqual(self.pin("0.5.3").stdout.strip(), "1.1.0")
        self.assertIn("## 1.1.0 (unreleased)\n\n" + self.bullet("0.5.3") + "\n- New input.\n", self.changelog.read_text())

    def test_before_the_first_release_the_entry_keeps_its_version(self):
        self.changelog.write_text(self.HEAD + "## 1.0.0 (unreleased)\n\n- The first release.\n")
        self.assertEqual(self.pin("0.5.3").stdout.strip(), "1.0.0")
        self.assertIn("## 1.0.0 (unreleased)\n\n" + self.bullet("0.5.3"), self.changelog.read_text())

    def test_the_pinned_version_again_changes_nothing(self):
        before = self.pin_file.read_text()
        result = self.pin("0.5.2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("already runs agd 0.5.2", result.stderr)
        self.assertEqual(self.pin_file.read_text(), before)
        self.assertEqual(self.changelog.read_text(), self.HEAD + self.RELEASED)

    def test_refuses_a_bad_version_or_checksum(self):
        for args in (["0.5"], ["0.5.3", "xyz"]):
            result = run(["bash", str(REPO / "scripts/action_pin.sh"), str(self.action), *args,
                          *([] if len(args) > 1 else [self.SUM])], self.action)
            self.assertEqual(result.returncode, 2, args)
            self.assertEqual(self.changelog.read_text(), self.HEAD + self.RELEASED)


class InstallTest(unittest.TestCase):
    """install.sh against a temporary agd repository, without network."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self._tmp.name)
        self.repo, self.home = base / "agd", base / "home"
        self.repo.mkdir()
        self.home.mkdir()
        run(["git", "init", "-q", "-b", "main"], self.repo)
        self.env = {k: v for k, v in GIT_ENV.items() if k != "AGD_INSTALL_DIR"}
        # install.sh fetches https://github.com/Zejnilovic/agd.git; make that the temporary repository.
        self.env.update({"HOME": str(self.home), "GIT_CONFIG_COUNT": "1",
                         "GIT_CONFIG_KEY_0": f"url.{self.repo.as_uri()}.insteadOf",
                         "GIT_CONFIG_VALUE_0": "https://github.com/Zejnilovic/agd.git"})

    def tearDown(self):
        self._tmp.cleanup()

    def release(self, version, tag=None):
        write(self.repo, "bin/agd", f'#!/usr/bin/env bash\nversion={version}\n'
                                    f'[ "${{1:-}}" = --version ] && echo "agd $version"\n')
        run(["git", "add", "-A"], self.repo)
        self.assertEqual(run(["git", "commit", "-q", "-m", version], self.repo).returncode, 0)
        run(["git", "tag", tag or f"v{version}"], self.repo)

    def install(self, *args, piped=False):
        """Runs install.sh, or pipes it into bash the way curl ... | bash does."""
        if piped:
            with INSTALL.open("rb") as script:
                return run_bash([BASH, "-s", "--", *args], stdin=script, env=self.env, capture_output=True, text=True)
        return run_bash([BASH, str(INSTALL), *args], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True)

    def installed(self, folder):
        agd = pathlib.Path(folder) / "agd"
        self.assertTrue(os.access(agd, os.X_OK), agd)
        return run_bash([BASH, str(agd), "--version"], capture_output=True, text=True).stdout.strip()

    def test_script_has_no_syntax_errors(self):
        result = run_bash([BASH, "-n", str(INSTALL)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_piped_install_takes_the_latest_release_into_local_bin_and_says_how_to_reach_it(self):
        self.release("0.1.0")
        self.release("0.2.0")
        self.release("0.3.0", tag="v0.3.0-rc.1")
        result = self.install(piped=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.installed(self.home / ".local/bin"), "agd 0.2.0")
        self.assertIn("Installed agd 0.2.0", result.stdout)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', result.stdout)

    def test_installs_a_given_release_then_updates_it(self):
        self.release("0.1.0")
        self.release("0.2.0")
        folder = self.home / "tools"
        self.env["PATH"] = f"{folder}{os.pathsep}{self.env['PATH']}"
        result = self.install("--version", "0.1.0", "--dir", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed(folder), "agd 0.1.0")
        self.assertNotIn("export PATH", result.stdout)
        result = self.install("--dir", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed(folder), "agd 0.2.0")
        self.assertIn("Replaced agd 0.1.0 with 0.2.0", result.stdout)
        result = self.install("--dir", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agd 0.2.0 is already installed", result.stdout)

    def test_unknown_release_is_refused_and_nothing_is_written(self):
        self.release("0.1.0")
        self.release("0.2.0")
        result = self.install("--version", "9.9.9")
        self.assertEqual(result.returncode, 2)
        self.assertIn("9.9.9", result.stderr)
        self.assertIn("0.1.0 0.2.0", result.stderr)
        self.assertFalse((self.home / ".local").exists())

    def test_install_dir_from_the_environment_and_a_note_when_another_agd_comes_first(self):
        self.release("0.1.0")
        first, folder = self.home / "first", self.home / "tools"
        write(first, "agd", "#!/usr/bin/env bash\necho other\n")
        (first / "agd").chmod(0o755)
        self.env.update({"AGD_INSTALL_DIR": str(folder), "PATH": f"{first}{os.pathsep}{folder}{os.pathsep}{self.env['PATH']}"})
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed(folder), "agd 0.1.0")
        self.assertIn(f"{first}/agd comes first", result.stdout)


class AgdCase(unittest.TestCase):
    """bin/agd against a temporary source repo and cache, without network."""

    PACKS = ("min-agd 0.1.0\n\npack core\n  AGENTS.md\n  CLAUDE.md\n  .claude/agents/developer.md\n"
             "  .claude/skills/implementation/\n\npack flask requires core\n  .claude/agents/flask-developer.md\n"
             "  .claude/skills/flask/\n\npack react requires core\n  .claude/agents/react-developer.md\n"
             "  .claude/skills/react/\n")
    KIT = {
        "AGENTS.md": "<!-- agentic-defaults {v}. From agentic-defaults down to \"This project\". -->\n\n"
                     "# Working agreement\n\n- Rule one.\n\n## This project\n\n- `make test`: ...\n",
        "CLAUDE.md": "@AGENTS.md\n",
        ".claude/agents/developer.md": "---\nname: developer\ndescription: Builds things.\nmodel: haiku\n"
                                       "skills:\n  - implementation\n---\n\nDeveloper rules.\n",
        ".claude/skills/implementation/SKILL.md": "---\nname: implementation\ndescription: How to build.\n---\n\nBuild.\n",
        ".claude/skills/implementation/check.sh": "#!/usr/bin/env bash\necho ok\n",
        ".claude/agents/flask-developer.md": "---\nname: flask-developer\ndescription: Flask.\nmodel: haiku\n---\n\nFlask.\n",
        ".claude/skills/flask/SKILL.md": "---\nname: flask\ndescription: Flask practices.\n---\n\nFlask.\n",
        ".claude/agents/react-developer.md": "---\nname: react-developer\ndescription: React.\nmodel: haiku\n---\n\nReact.\n",
        ".claude/skills/react/SKILL.md": "---\nname: react\ndescription: React practices.\n---\n\nReact.\n",
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self._tmp.name)
        self.source, self.project, self.cache = base / "source", base / "project", base / "cache"
        self.home = base / "home"
        self.source.mkdir()
        self.project.mkdir()
        self.home.mkdir()
        run(["git", "init", "-q", "-b", "main"], self.source)
        self.env = {**GIT_ENV, "AGD_SOURCE": str(self.source), "AGD_CACHE": str(self.cache), "HOME": str(self.home)}

    def tearDown(self):
        self._tmp.cleanup()

    def release(self, version, changes=None, packs=None):
        """Commits KIT with changes and tags it v<version>. A change of None deletes the file; files added by
        earlier changes stay until deleted. packs=False releases without packs.txt."""
        for rel, text in {**self.KIT, **(changes or {})}.items():
            if text is None:
                (self.source / "kit" / rel).unlink()
            else:
                write(self.source, f"kit/{rel}", text.replace("{v}", version))
        if packs is False:
            (self.source / "packs.txt").unlink(missing_ok=True)
        else:
            write(self.source, "packs.txt", packs or self.PACKS)
        write(self.source, "VERSION", version + "\n")
        run(["git", "add", "-A"], self.source)
        run(["git", "update-index", "--chmod=+x", "kit/.claude/skills/implementation/check.sh"], self.source)
        self.assertEqual(run(["git", "commit", "-q", "-m", version], self.source).returncode, 0)
        run(["git", "tag", f"v{version}"], self.source)

    def agd(self, *args):
        return run_bash([BASH, str(AGD), "-C", str(self.project), *args], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def agd_answering(self, answer, *args):
        """Runs agd with a terminal as its input, and types answer into it."""
        if WINDOWS:
            self.skipTest("Python has no pseudo-terminals on Windows")
        import pty

        terminal, agd_side = pty.openpty()
        try:
            process = subprocess.Popen([BASH, str(AGD), "-C", str(self.project), *args], env=self.env,
                                       stdin=agd_side, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            os.close(agd_side)
            os.write(terminal, (answer + "\n").encode())
            out, err = process.communicate(timeout=60)
        finally:
            os.close(terminal)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    def lock_lines(self, kind):
        lines = paths((self.project / ".agd.lock").read_text()).splitlines()
        return [line for line in lines if line.startswith(kind + " ")]

    def blob(self, version, rel):
        return run(["git", "rev-parse", f"v{version}:kit/{rel}"], self.source).stdout.strip()


class AgdInitTest(AgdCase):
    def test_init_installs_every_pack_of_the_latest_release_and_writes_a_sorted_lock(self):
        self.release("1.0.0")
        self.release("1.1.0", {".claude/agents/developer.md": self.KIT[".claude/agents/developer.md"] + "New rule.\n"})
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        for rel in self.KIT:
            self.assertTrue((self.project / rel).is_file(), rel)
        self.assertIn("New rule.", (self.project / ".claude/agents/developer.md").read_text())
        self.assertTrue(os.access(self.project / ".claude/skills/implementation/check.sh", os.X_OK))
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.1.0"])
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults flask",
                                                   "pack agentic-defaults react"])
        files = self.lock_lines("file")
        self.assertEqual(files, sorted(files))
        self.assertEqual(len(files), len(self.KIT))
        developer = ".claude/agents/developer.md"
        self.assertIn(f"file agentic-defaults {developer} {self.blob('1.1.0', developer)}", files)

    def test_with_installs_only_the_named_packs_and_what_they_require(self):
        self.release("1.0.0")
        result = self.agd("init", "--with", "flask")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / ".claude/agents/flask-developer.md").exists())
        self.assertTrue((self.project / ".claude/agents/developer.md").exists())
        self.assertFalse((self.project / ".claude/agents/react-developer.md").exists())
        self.assertFalse((self.project / ".claude/skills/react").exists())
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults flask"])

    def test_unknown_pack_is_refused_and_nothing_is_written(self):
        self.release("1.0.0")
        result = self.agd("init", "--with", "flask,vue")
        self.assertEqual(result.returncode, 2)
        self.assertIn("vue", result.stderr)
        self.assertIn("react", result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_taken_path_is_skipped_and_reported(self):
        self.release("1.0.0")
        write(self.project, ".claude/agents/developer.md", "Our own developer.\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"taken\s+\.claude/agents/developer\.md")
        self.assertEqual((self.project / ".claude/agents/developer.md").read_text(), "Our own developer.\n")
        self.assertFalse([line for line in self.lock_lines("file") if " .claude/agents/developer.md " in line])

    def test_ignored_paths_are_not_installed(self):
        self.release("1.0.0")
        write(self.project, ".agd-ignore", "# No React agent here\n.claude/agents/react-developer.md\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / ".claude/agents/react-developer.md").exists())
        self.assertTrue((self.project / ".claude/skills/react/SKILL.md").exists())
        self.assertFalse([line for line in self.lock_lines("file") if "react-developer" in line])

    def test_release_without_packs_file_is_one_core_pack(self):
        self.release("1.0.0", packs=False)
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        for rel in self.KIT:
            self.assertTrue((self.project / rel).is_file(), rel)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core"])

    def test_kit_needing_a_newer_agd_is_refused(self):
        self.release("1.0.0", packs=self.PACKS.replace("min-agd 0.1.0", "min-agd 99.0.0"))
        result = self.agd("init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("99.0.0", result.stderr)
        self.assertIn("https://zejnilovic.github.io/agd/install/", result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def assert_init_changes_nothing(self, rel, *args):
        before = sorted(self.project.rglob("*"))
        lock = self.project / ".agd.lock"
        was = lock.read_text() if lock.exists() else None
        result = self.agd("init", *args)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(rel, result.stderr)
        self.assertIn("nothing was installed", result.stderr)
        self.assertEqual(sorted(self.project.rglob("*")), before)
        self.assertEqual(lock.read_text() if lock.exists() else None, was)

    def assert_init_installs_everything(self, *args):
        result = self.agd("init", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("taken", result.stdout)
        verify = self.agd("verify")
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

    def test_init_changes_nothing_when_a_file_is_where_the_kit_has_a_folder(self):
        self.release("1.0.0")
        write(self.project, ".claude/skills", "notes\n")
        self.assert_init_changes_nothing(".claude/skills")
        (self.project / ".claude/skills").unlink()
        self.assert_init_installs_everything()
        self.assertEqual(len(self.lock_lines("file")), len(self.KIT))

    @unittest.skipUnless(CAN_DENY_WRITING, "this user can write everywhere, or this is Windows")
    def test_init_changes_nothing_when_it_cant_write_a_folder_or_the_lock(self):
        self.release("1.0.0")
        skills = self.project / ".claude/skills"
        skills.mkdir(parents=True)
        skills.chmod(0o555)
        self.assert_init_changes_nothing(".claude/skills")
        skills.chmod(0o755)
        self.assert_init_installs_everything()

        # A second source needs to write the lock that is there.
        other = pathlib.Path(self._tmp.name) / "other"
        write(other, "kit/.claude/agents/other.md", "Other.\n")
        write(other, "packs.txt", "pack core\n  .claude/\n")
        for args in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-qm", "1"], ["git", "tag", "v1.0.0"]):
            run(args, other)
        lock = self.project / ".agd.lock"
        lock.chmod(0o444)
        self.assert_init_changes_nothing(".agd.lock", str(other))
        lock.chmod(0o644)
        self.assert_init_installs_everything(str(other))

    def test_a_stop_signal_while_init_writes_waits_until_it_is_done(self):
        self.release("1.0.0")
        # agd makes a folder in the project for each file, with the lock still to write.
        tools = pathlib.Path(self._tmp.name) / "tools"
        write(tools, "mkdir", f'#!/bin/sh\ncase "$*" in */project/*) kill -TERM "$PPID" ;; esac\n'
                              f'exec "{pathlib.Path(shutil.which("mkdir"))}" "$@"\n')
        (tools / "mkdir").chmod(0o755)
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.assert_init_installs_everything()

    def test_init_refuses_a_project_that_is_set_up(self):
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        result = self.agd("init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd status", result.stderr)

    def test_init_points_a_copied_kit_to_adopt(self):
        self.release("1.0.0")
        write(self.project, "AGENTS.md", "<!-- agentic-defaults 0.3.0. From agentic-defaults down. -->\n# Rules\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd adopt", result.stderr)
        self.assertFalse((self.project / ".agd.lock").exists())

    def test_status_after_init_has_nothing_to_do(self):
        self.release("1.0.0")
        self.agd("init")
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing to do", result.stdout)

    def test_status_reports_a_newer_release(self):
        self.release("1.0.0")
        self.agd("init")
        self.release("1.1.0", {".claude/skills/flask/SKILL.md": "---\nname: flask\ndescription: New.\n---\n"})
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1.1.0", result.stdout)
        self.assertIn("agd update", result.stdout)
        self.assertNotIn("Nothing to do", result.stdout)

    def test_status_reports_edited_and_deleted_kit_files(self):
        self.release("1.0.0")
        self.agd("init")
        write(self.project, ".claude/skills/flask/SKILL.md", "changed\n")
        os.remove(self.project / ".claude/agents/react-developer.md")
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"edited\s+\.claude/skills/flask/SKILL\.md")
        self.assertRegex(result.stdout, r"deleted\s+\.claude/agents/react-developer\.md")
        self.assertNotIn("Nothing to do", result.stdout)

    def test_offline_works_from_the_cache_and_needs_one(self):
        self.release("1.0.0")
        result = self.agd("--offline", "init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--offline", result.stderr)
        self.assertEqual(self.agd("init").returncode, 0)
        self.source.rename(self.source.with_name("moved"))
        result = self.agd("status")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--offline", result.stderr)
        result = self.agd("status", "--offline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing to do", result.stdout)

    def test_version_matches_and_help_lists_the_commands(self):
        result = self.agd("--version")
        self.assertEqual(result.stdout.strip(), "agd " + (REPO / "VERSION").read_text().strip())
        result = self.agd("--help")
        self.assertEqual(result.returncode, 0)
        for command in ("init", "status", "--offline", "-C", "https://zejnilovic.github.io/agd"):
            self.assertIn(command, result.stdout)

    def test_unknown_command_points_to_help(self):
        result = self.agd("frobnicate")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd --help", result.stderr)


class AgdAnySourceTest(AgdCase):
    """agd with sources other than agentic-defaults, and the project file names."""

    def github(self, repo, path, host="github.com"):
        """Makes https://<host>/<repo>.git fetch from the local path."""
        url = f"https://{host}/{repo}.git"
        self.env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{path}.insteadOf", "GIT_CONFIG_VALUE_0": url})
        return url

    def root_source(self):
        """A repository that keeps its setup at its root, next to files that aren't part of it."""
        repo = pathlib.Path(self._tmp.name) / "team-kit"
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)
        write(repo, "README.md", "About our setup.\n")
        write(repo, "packs.txt", "root .\n\npack core\n  .claude/agents/team-reviewer.md\n  .claude/skills/team/\n")
        write(repo, ".claude/agents/team-reviewer.md", "---\nname: team-reviewer\ndescription: Reviews.\nmodel: sonnet\n---\n\nReview.\n\nCheck the tests.\n")
        write(repo, ".claude/skills/team/SKILL.md", "---\nname: team\ndescription: Our ways.\n---\n\nOur ways.\n")
        run(["git", "add", "-A"], repo)
        run(["git", "commit", "-q", "-m", "1.0.0"], repo)
        run(["git", "tag", "v1.0.0"], repo)
        return repo

    def skills_folder_source(self, packs=None):
        """A repository in another tool's layout: its skills in skills/, with no kit/."""
        repo = pathlib.Path(self._tmp.name) / "skills-repo"
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)
        write(repo, "skills/foo/SKILL.md", "---\nname: foo\ndescription: Foo.\n---\n\nFoo.\n")
        if packs:
            write(repo, "packs.txt", packs)
        run(["git", "add", "-A"], repo)
        run(["git", "commit", "-q", "-m", "1.0.0"], repo)
        run(["git", "tag", "v1.0.0"], repo)
        return repo

    def assert_stops_on_no_files(self, result):
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no files to install", result.stderr)
        self.assertIn("kit/", result.stderr)
        self.assertIn("packs.txt", result.stderr)
        self.assertNotIn("Installed", result.stdout)

    def test_init_stops_on_a_release_with_no_files_to_install(self):
        repo = self.skills_folder_source()
        self.assert_stops_on_no_files(self.agd("init", str(repo)))
        self.assertEqual(list(self.project.iterdir()), [])

    def test_init_stops_on_a_commit_with_no_files_to_install(self):
        repo = self.skills_folder_source()
        sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
        self.assert_stops_on_no_files(self.agd("init", f"{repo}@{sha}"))
        self.assertEqual(list(self.project.iterdir()), [])

    def test_init_stops_on_packs_that_list_no_files(self):
        repo = self.skills_folder_source("root .\n\npack all\n")
        self.assert_stops_on_no_files(self.agd("init", str(repo)))
        self.assertEqual(list(self.project.iterdir()), [])

    def test_adding_a_source_with_no_files_leaves_the_project_as_it_was(self):
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        lock = (self.project / ".agd.lock").read_text()
        self.assert_stops_on_no_files(self.agd("init", str(self.skills_folder_source())))
        self.assertEqual((self.project / ".agd.lock").read_text(), lock)

    def test_init_stops_when_the_named_pack_has_no_files(self):
        self.release("1.0.0", packs=self.PACKS + "\npack empty\n")
        self.assert_stops_on_no_files(self.agd("init", "--with", "empty"))
        self.assertEqual(list(self.project.iterdir()), [])

    def test_a_pack_with_no_files_installs_what_it_requires(self):
        self.release("1.0.0", packs=self.PACKS + "\npack all requires flask\n")
        result = self.agd("init", "--with", "all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / ".claude/agents/flask-developer.md").is_file())

    def test_a_release_whose_files_are_all_ignored_or_taken_still_installs(self):
        repo = self.root_source()
        write(self.project, ".agd-ignore", ".claude/agents/team-reviewer.md\n")
        write(self.project, ".claude/skills/team/SKILL.md", "Our own.\n")
        result = self.agd("init", str(repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 files", result.stdout)
        self.assertIn("1 taken", result.stdout)
        self.assertIn("1 ignored", result.stdout)

    def test_project_files_have_agd_names(self):
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        self.assertTrue((self.project / ".agd.lock").is_file())
        self.assertFalse((self.project / ".agentic-defaults.lock").exists())

    def test_init_from_owner_repo_names_the_source_after_the_repository(self):
        self.release("1.0.0")
        url = self.github("example/team-kit", self.source)
        result = self.agd("init", "example/team-kit")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source team-kit {url} 1.0.0"])
        self.assertTrue((self.project / ".claude/agents/developer.md").is_file())

    def test_init_from_a_name_with_a_host(self):
        self.release("1.0.0")
        self.release("1.1.0")
        for host, repo, given in (("git.corp.example", "team/team-kit", "git.corp.example/team/team-kit@1.0.0"),
                                  ("gitlab.example.com", "group/sub-group/team-kit", "gitlab.example.com/group/sub-group/team-kit.git@1.0.0"),
                                  ("github.com", "example/team-kit", "github.com/example/team-kit@1.0.0")):
            with self.subTest(given):
                url = self.github(repo, self.source, host)
                result = self.agd("init", given)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.lock_lines("source"), [f"source team-kit {url} 1.0.0"])
                # Other commands take the name as init was given it.
                name = given.removesuffix("@1.0.0")
                self.assertEqual(self.agd("pin", name).returncode, 0)
                self.assertEqual(self.lock_lines("pin"), ["pin team-kit"])
                completion = run_bash([BASH, str(AGD), "__complete", "init", f"{name}@"], cwd=self.project, env=self.env,
                                            stdin=subprocess.DEVNULL, capture_output=True, text=True)
                self.assertEqual(sorted(completion.stdout.split()), [f"{name}@1.0.0", f"{name}@1.1.0"])
                self.assertEqual(self.agd("uninstall", "--yes").returncode, 0)

    def test_a_folder_comes_before_a_name_with_a_host(self):
        self.release("1.0.0")
        folder = self.project / "git.corp.example/team/team-kit"
        run(["git", "clone", "-q", str(self.source), str(folder)], self.project)
        result = run_bash([BASH, str(AGD), "init", "git.corp.example/team/team-kit"], cwd=self.project, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(self.lock_lines("source")[0], r"^source team-kit (/|[A-Z]:/).*/git\.corp\.example/team/team-kit 1\.0\.0$")

    def test_a_path_that_is_no_name_with_a_host_is_refused(self):
        for given in ("team/sub/team-kit", "git.corp.example/../team-kit", "git.corp.example//team-kit", "git.corp.example/team/..",
                      "-git.corp.example/team/team-kit", ".example/team/team-kit"):
            with self.subTest(given):
                result = self.agd("init", given)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("can't fetch", result.stderr)
        self.assertIn("host/owner/repo", self.agd("init", "team/sub/team-kit").stderr)

    def test_init_from_a_local_path_says_it_works_only_here(self):
        self.release("1.0.0")
        result = self.agd("init", str(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source source {self.source} 1.0.0"])
        self.assertIn("only on this machine", result.stdout)

    def test_unknown_source_form_is_refused(self):
        result = self.agd("init", "not a source")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a source isn't a git URL, a local path or a GitHub owner/repo", result.stderr)

    def test_source_with_its_setup_at_its_root_installs_only_its_packs(self):
        repo = self.root_source()
        result = self.agd("init", str(repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / ".claude/agents/team-reviewer.md").is_file())
        self.assertTrue((self.project / ".claude/skills/team/SKILL.md").is_file())
        self.assertFalse((self.project / "README.md").exists())
        self.assertFalse((self.project / "packs.txt").exists())
        self.assertIn("Nothing to do", self.agd("status").stdout)

        reviewer = ".claude/agents/team-reviewer.md"
        write(self.project, reviewer, (self.project / reviewer).read_text() + "Our line.\n")
        write(repo, reviewer, (repo / reviewer).read_text().replace("Review.", "Review carefully."))
        run(["git", "commit", "-q", "-am", "1.1.0"], repo)
        run(["git", "tag", "v1.1.0"], repo)
        diff = self.agd("diff", reviewer)
        self.assertEqual(diff.returncode, 0, diff.stderr)
        self.assertIn("+Review carefully.", diff.stdout)
        merged = self.agd("merge", reviewer)
        self.assertEqual(merged.returncode, 0, merged.stderr)
        text = (self.project / reviewer).read_text()
        self.assertIn("Review carefully.", text)
        self.assertIn("Our line.", text)

    def test_old_ignore_file_still_keeps_paths_out(self):
        self.release("1.0.0")
        write(self.project, ".agentic-defaults-ignore", ".claude/agents/react-developer.md\n")
        self.assertEqual(self.agd("init").returncode, 0)
        self.assertFalse((self.project / ".claude/agents/react-developer.md").exists())
        self.assertTrue((self.project / ".claude/agents/flask-developer.md").exists())


class AgdSourceTest(AgdCase):
    """A team's source on top of agentic-defaults."""

    DEV = ".claude/agents/developer.md"
    TEAM_REVIEWER = ".claude/agents/team-reviewer.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")

    def team(self, files=None, packs=None, version="1.0.0", folder="team"):
        """Creates or releases a team source that keeps its setup at its root."""
        repo = pathlib.Path(self._tmp.name) / folder
        if not repo.exists():
            repo.mkdir(parents=True)
            run(["git", "init", "-q", "-b", "main"], repo)
        for rel, text in (files or {self.TEAM_REVIEWER: "---\nname: team-reviewer\ndescription: Ours.\n---\n\nReview.\n"}).items():
            write(repo, rel, text)
        write(repo, "packs.txt", packs or ("root .\n\npack review requires agentic-defaults:core\n"
                                           f"  {self.TEAM_REVIEWER}\n"))
        run(["git", "add", "-A"], repo)
        run(["git", "commit", "-q", "-m", version], repo)
        run(["git", "tag", f"v{version}"], repo)
        return repo

    def init(self, *args):
        result = self.agd("init", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def read(self, rel):
        return (self.project / rel).read_text()

    def lock(self):
        return paths((self.project / ".agd.lock").read_text())

    def test_init_of_a_second_source_adds_it_next_to_ours(self):
        self.init()
        team = self.team()
        self.init(str(team))
        self.assertTrue((self.project / self.TEAM_REVIEWER).is_file())
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0",
                                                     f"source team {team} 1.0.0"])
        self.assertIn("pack team review", self.lock_lines("pack"))
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_a_pack_that_requires_another_sources_pack_needs_it_installed(self):
        result = self.agd("init", str(self.team()))
        self.assertEqual(result.returncode, 2)
        self.assertIn("agentic-defaults:core", result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_a_shared_path_stops_with_both_names_until_one_is_ignored(self):
        self.init()
        team = self.team({self.DEV: "---\nname: developer\ndescription: Team developer.\n---\n\nTeam rules.\n"},
                         "root .\n\npack devs requires agentic-defaults:core\n  .claude/agents/developer.md\n")
        before = self.lock()
        result = self.agd("init", str(team))
        self.assertEqual(result.returncode, 2)
        for text in (self.DEV, "agentic-defaults", "team:", "agentic-defaults:"):
            self.assertIn(text, result.stderr)
        self.assertEqual(self.lock(), before)

        write(self.project, ".agd-ignore", f"team:{self.DEV}\n")
        self.init(str(team))
        self.assertIn("Developer rules.", self.read(self.DEV))

        write(self.project, ".agd-ignore", f"agentic-defaults:{self.DEV}\n")
        (self.project / ".agd.lock").write_text(before)
        self.init(str(team))
        self.assertIn("Team rules.", self.read(self.DEV))
        self.assertIn(f"file team {self.DEV} ", self.lock())
        self.assertNotIn(f"file agentic-defaults {self.DEV} ", self.lock())
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def team_developer(self):
        return self.team({self.DEV: "---\nname: developer\ndescription: Team developer.\n---\n\nTeam rules.\n"},
                         "root .\n\npack devs requires agentic-defaults:core\n  .claude/agents/developer.md\n")

    def test_replacing_a_changed_file_asks_first(self):
        self.init()
        write(self.project, self.DEV, self.read(self.DEV).replace("model: haiku", "model: opus"))
        write(self.project, ".agd-ignore", f"agentic-defaults:{self.DEV}\n")
        changed, before, team = self.read(self.DEV), self.lock(), self.team_developer()

        result = self.agd("init", str(team))
        self.assertEqual(result.returncode, 2)
        self.assertIn(self.DEV, result.stdout + result.stderr)
        self.assertIn("--yes", result.stderr)
        self.assertEqual((self.read(self.DEV), self.lock()), (changed, before))

        result = self.agd_answering("n", "init", str(team))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.read(self.DEV), self.lock()), (changed, before))

        result = self.agd("init", str(team), "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Team rules.", self.read(self.DEV))
        self.assertIn(f"file team {self.DEV} ", self.lock())
        self.assertNotIn(f"file agentic-defaults {self.DEV} ", self.lock())

    def test_a_file_given_away_after_an_update_is_replaced_after_asking(self):
        self.init()
        write(self.project, self.DEV, self.read(self.DEV).replace("Developer rules.", "Our rules."))
        write(self.project, ".agd-ignore", f"agentic-defaults:{self.DEV}\n")
        self.assertEqual(self.agd("update").returncode, 0)
        self.assertNotIn(f" {self.DEV} ", self.lock())
        team = self.team_developer()
        self.assertEqual(self.agd("init", str(team)).returncode, 2)
        result = self.agd("init", str(team), "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Team rules.", self.read(self.DEV))
        self.assertIn(f"file team {self.DEV} ", self.lock())

    def test_a_second_source_with_the_same_name_is_refused(self):
        self.init()
        self.init(str(self.team()))
        result = self.agd("init", str(self.team(folder="other/team")))
        self.assertEqual(result.returncode, 2)
        self.assertIn("already has a source named team", result.stderr)

    def test_update_moves_every_source(self):
        self.init()
        team = self.team()
        self.init(str(team))
        self.team({self.TEAM_REVIEWER: "---\nname: team-reviewer\ndescription: Ours.\n---\n\nReview twice.\n"},
                  version="1.1.0")
        self.assertRegex(self.agd("status").stdout, r"update\s+\.claude/agents/team-reviewer\.md")
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Review twice.", self.read(self.TEAM_REVIEWER))
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0",
                                                     f"source team {team} 1.1.0"])

    GONE = ".claude/skills/react/SKILL.md"
    ADDED = ".claude/skills/implementation/more.md"

    def update_due(self):
        """Both sources installed, and a release of the first that updates, adds and removes a file. Returns the team source."""
        self.init()
        team = self.team()
        self.init(str(team))
        self.release("1.1.0", {self.DEV: self.KIT[self.DEV].replace("Developer rules.", "New rules."),
                               self.ADDED: "More.\n", self.GONE: None})
        return team

    def files(self):
        return {str(path.relative_to(self.project)): path.read_text()
                for path in self.project.rglob("*") if path.is_file()}

    def assert_update_changes_nothing_then_works(self, message, repair):
        before = self.files()
        result = self.agd("update")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(self.files(), before)
        repair()
        self.assert_updated(self.agd("update"))

    def assert_updated(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("New rules.", self.read(self.DEV))
        self.assertTrue((self.project / self.ADDED).exists())
        self.assertFalse((self.project / self.GONE).exists())
        verify = self.agd("verify")
        self.assertEqual(verify.returncode, 0, verify.stdout)
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_update_changes_nothing_when_a_later_source_cant_be_fetched(self):
        team = self.update_due()
        away = team.with_name("away")
        team.rename(away)
        self.assert_update_changes_nothing_then_works("can't fetch", lambda: away.rename(team))

    def test_update_changes_nothing_when_a_later_source_moved_its_tag(self):
        team = self.update_due()
        installed = run(["git", "rev-parse", "v1.0.0"], team).stdout.strip()
        self.team({self.TEAM_REVIEWER: "Approve.\n"}, version="1.0.1")
        run(["git", "tag", "-f", "v1.0.0"], team)
        run(["git", "tag", "-d", "v1.0.1"], team)
        self.assert_update_changes_nothing_then_works(
            "moved tag", lambda: run(["git", "tag", "-f", "v1.0.0", installed], team))

    def test_update_changes_nothing_when_a_later_source_needs_a_newer_agd(self):
        team = self.update_due()
        packs = (team / "packs.txt").read_text()
        self.team(packs="min-agd 99.0.0\n" + packs, version="1.1.0")
        self.assert_update_changes_nothing_then_works("needs agd 99.0.0", lambda: self.team(packs=packs, version="1.2.0"))

    @unittest.skipUnless(CAN_DENY_WRITING, "this user can write everywhere, or this is Windows")
    def test_update_changes_nothing_when_it_cant_write_a_file(self):
        self.update_due()
        for rel, mode in ((".claude/skills/implementation", 0o555), (".claude/skills/react", 0o555),
                          (self.DEV, 0o444), (".agd.lock", 0o444)):
            with self.subTest(rel):
                path = self.project / rel
                usual = path.stat().st_mode
                path.chmod(mode)
                self.addCleanup(lambda path=path, usual=usual: path.exists() and path.chmod(usual))
                before = self.files()
                result = self.agd("update")
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("can't", result.stderr)
                self.assertIn(rel, result.stderr)
                self.assertEqual(self.files(), before)
                path.chmod(usual)
        self.assert_updated(self.agd("update"))

    def test_a_stop_signal_while_update_writes_waits_until_it_is_done(self):
        self.update_due()
        # The first folder agd makes is for the added file, with the lock still to write.
        tools = pathlib.Path(self._tmp.name) / "tools"
        write(tools, "mkdir", f'#!/bin/sh\nkill -TERM "$PPID"\nexec "{pathlib.Path(shutil.which("mkdir"))}" "$@"\n')
        (tools / "mkdir").chmod(0o755)
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.assert_updated(self.agd("update"))

    def test_a_path_two_sources_add_goes_to_the_first(self):
        team = self.update_due()
        self.team({self.ADDED: "Theirs.\n"}, version="1.1.0",
                  packs=f"root .\n\npack review\n  {self.TEAM_REVIEWER}\n  {self.ADDED}\n")
        self.assertRegex(self.agd("status").stdout, rf"taken\s+{re.escape(self.ADDED)}")
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.ADDED), "More.\n")
        self.assertRegex(result.stdout, rf"taken\s+{re.escape(self.ADDED)}")
        self.assertEqual([line.split()[1] for line in self.lock_lines("file") if f" {self.ADDED} " in line],
                         ["agentic-defaults"])
        self.assertEqual(self.lock_lines("source")[1], f"source team {team} 1.1.0")

    def test_a_path_that_moves_to_a_later_source_is_installed_from_it(self):
        self.update_due()
        self.team({self.GONE: "Theirs.\n"}, version="1.1.0",
                  packs=f"root .\n\npack review\n  {self.TEAM_REVIEWER}\n  {self.GONE}\n")
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.GONE), "Theirs.\n")
        self.assertEqual([line.split()[1] for line in self.lock_lines("file") if f" {self.GONE} " in line], ["team"])

    def test_source_list_and_source_remove(self):
        self.init()
        team = self.team()
        self.init(str(team))
        listing = self.agd("source", "list")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("agentic-defaults", listing.stdout)
        self.assertIn(f"team 1.0.0 {team}", listing.stdout)
        result = self.agd("source", "remove", "agentic-defaults")
        self.assertEqual(result.returncode, 2)
        self.assertIn("team", result.stderr)
        result = self.agd("source", "remove", "team")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / self.TEAM_REVIEWER).exists())
        self.assertNotIn(" team ", self.lock().replace("\n", " \n"))
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_update_to_moves_the_named_source_and_leaves_the_others(self):
        self.init()
        team = self.team()
        self.init(str(team))
        self.release("1.1.0", {self.DEV: self.KIT[self.DEV].replace("Developer rules.", "New rules.")})
        self.team({self.TEAM_REVIEWER: "---\nname: team-reviewer\ndescription: Ours.\n---\n\nReview twice.\n"},
                  version="1.1.0")
        before = self.lock()

        result = self.agd("update", "--to", "1.1.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--to team@1.1.0", result.stderr)
        result = self.agd("update", "--to", "nobody@1.1.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no source named nobody", result.stderr)
        self.assertEqual(self.lock(), before)

        completion = run_bash([BASH, str(AGD), "__complete", "update", "--to", ""], cwd=self.project,
                                    env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(completion.stdout.split(), ["agentic-defaults@1.0.0", "agentic-defaults@1.1.0",
                                                     "team@1.0.0", "team@1.1.0"])

        result = self.agd("update", "--to", "team@1.1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Review twice.", self.read(self.TEAM_REVIEWER))
        self.assertIn("Developer rules.", self.read(self.DEV))
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0",
                                                     f"source team {team} 1.1.0"])
        for kind in ("commit", "pack", "file"):
            self.assertEqual([l for l in self.lock_lines(kind) if " agentic-defaults " in l + " "],
                             [l for l in before.splitlines() if l.startswith(f"{kind} agentic-defaults ")])

    def test_a_moved_tag_of_one_of_several_sources_is_accepted_by_name(self):
        self.init()
        team = self.team()
        self.init(str(team))
        self.team({self.TEAM_REVIEWER: "---\nname: team-reviewer\ndescription: Ours.\n---\n\nApprove.\n"})
        run(["git", "tag", "-f", "v1.0.0"], team)
        result = self.agd("status")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd update --to team@1.0.0", result.stderr)
        result = self.agd("update", "--to", "team@1.0.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Approve.", self.read(self.TEAM_REVIEWER))
        self.assertEqual(self.agd("status").returncode, 0)

    FLASK = ".claude/agents/flask-developer.md"

    def uninstallable(self):
        """Both sources installed, the developer and flask agents changed, and an ignore file."""
        self.init()
        self.init(str(self.team()))
        write(self.project, self.DEV, self.read(self.DEV).replace("Developer rules.", "Our rules."))
        write(self.project, self.FLASK, self.read(self.FLASK).replace("Flask.\n", "Our Flask.\n"))
        write(self.project, ".agd-ignore", ".claude/agents/react-developer.md\n")
        return self.lock()

    def assert_uninstalled(self, kept):
        for rel in ("AGENTS.md", "CLAUDE.md", self.TEAM_REVIEWER, ".claude/skills/implementation/SKILL.md"):
            self.assertFalse((self.project / rel).exists(), rel)
        self.assertFalse((self.project / ".claude/skills").exists())
        self.assertFalse((self.project / ".agd.lock").exists())
        self.assertTrue((self.project / ".agd-ignore").is_file())
        self.assertEqual([rel for rel in (self.DEV, self.FLASK) if (self.project / rel).exists()], kept)
        if self.DEV in kept:
            self.assertIn("Our rules.", self.read(self.DEV))

    def test_uninstall_without_a_terminal_lists_everything_and_needs_yes(self):
        before = self.uninstallable()
        result = self.agd("uninstall")
        self.assertEqual(result.returncode, 2)
        self.assertRegex(result.stdout, r"delete\s+\.claude/agents/team-reviewer\.md")
        self.assertRegex(result.stdout, r"changed\s+\.claude/agents/developer\.md")
        self.assertRegex(result.stdout, r"delete\s+\.agd\.lock")
        self.assertIn("--yes", result.stderr)
        self.assertEqual(self.lock(), before)
        self.assertTrue((self.project / "AGENTS.md").is_file())

        result = self.agd("uninstall", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_uninstalled([self.DEV, self.FLASK])
        self.assertRegex(result.stdout, r"kept\s+\.claude/agents/developer\.md")
        self.assertIn("2 kept", result.stdout)

    def test_uninstall_asks_about_each_changed_file(self):
        self.uninstallable()
        result = self.agd_answering("y\n\ny", "uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_uninstalled([self.FLASK])

    def test_uninstall_answers_for_the_rest_of_the_changed_files(self):
        self.uninstallable()
        result = self.agd_answering("a\ny", "uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_uninstalled([])

        self.uninstallable()
        result = self.agd_answering("k\ny", "uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_uninstalled([self.DEV, self.FLASK])

    def test_uninstall_answered_no_changes_nothing(self):
        before = self.uninstallable()
        result = self.agd_answering("y\ny\nn", "uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing uninstalled", result.stdout)
        self.assertEqual(self.lock(), before)
        self.assertIn("Our rules.", self.read(self.DEV))
        self.assertTrue((self.project / "AGENTS.md").is_file())


class AgdAdoptTest(AgdCase):
    """agd adopt, for copies made by hand or by scripts/sync.sh before agd."""

    DEV = ".claude/agents/developer.md"
    REACT = (".claude/agents/react-developer.md", ".claude/skills/react/SKILL.md")

    def setUp(self):
        super().setUp()
        self.release("1.0.0")

    def copy(self, skip=()):
        """Copies the 1.0.0 kit into the project, as sync.sh did."""
        for rel, text in self.KIT.items():
            if rel not in skip:
                write(self.project, rel, text.replace("{v}", "1.0.0"))

    def snapshot(self):
        return {path.relative_to(self.project).as_posix(): path.read_bytes()
                for path in self.project.rglob("*") if path.is_file()}

    def test_adopt_locks_a_copy_without_changing_any_file(self):
        self.copy()
        write(self.project, self.DEV, self.KIT[self.DEV].replace("Developer rules.", "Our developer rules."))
        before = self.snapshot()
        result = self.agd("adopt")
        self.assertEqual(result.returncode, 0, result.stderr)
        after = self.snapshot()
        self.assertEqual(after.pop(".agd.lock").count(b"\nfile "), len(self.KIT))
        self.assertEqual(after, before)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0"])
        status = self.agd("status").stdout
        self.assertRegex(status, r"(?m)^edited\s+\.claude/agents/developer\.md$")
        self.assertEqual(status.count("edited"), 1)

    def test_packs_are_those_with_files_here(self):
        self.copy(skip=self.REACT)
        self.assertEqual(self.agd("adopt").returncode, 0)
        self.assertEqual([line.split()[2] for line in self.lock_lines("pack")], ["core", "flask"])
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_missing_files_of_a_pack_here_are_reported(self):
        self.copy(skip=self.REACT[1:])
        result = self.agd("adopt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"missing\s+\.claude/skills/react/SKILL\.md")
        self.assertRegex(self.agd("status").stdout, r"new\s+\.claude/skills/react/SKILL\.md")

    def test_old_ignore_file_keeps_paths_out_of_the_lock(self):
        self.copy()
        write(self.project, self.REACT[0], "Our own React agent.\n")
        write(self.project, ".agentic-defaults-ignore", "# Ours\n" + self.REACT[0] + "\n")
        self.assertEqual(self.agd("adopt").returncode, 0)
        self.assertFalse([line for line in self.lock_lines("file") if self.REACT[0] in line])
        self.assertEqual((self.project / self.REACT[0]).read_text(), "Our own React agent.\n")

    def test_a_copy_without_a_marker_needs_a_version(self):
        self.copy()
        write(self.project, "AGENTS.md", "# Our rules\n")
        result = self.agd("adopt")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd adopt @<version>", result.stderr)
        result = self.agd("adopt", "@1.0.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0"])

    def test_adopt_refuses_a_set_up_project_and_an_empty_one(self):
        result = self.agd("adopt", "@1.0.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd init", result.stderr)
        self.assertEqual(self.agd("init").returncode, 0)
        result = self.agd("adopt")
        self.assertEqual(result.returncode, 2)
        self.assertIn("already set up", result.stderr)


class AgdPacksTest(AgdCase):
    """agd add and agd remove."""

    API_PACKS = AgdCase.PACKS + "\npack api requires flask\n  .claude/skills/api/\n"
    API_SKILL = ".claude/skills/api/SKILL.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0", {self.API_SKILL: "---\nname: api\ndescription: API rules.\n---\n"}, packs=self.API_PACKS)

    def init(self, *args):
        result = self.agd("init", *args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def exists(self, rel):
        return (self.project / rel).exists()

    def locked(self, rel):
        return any(line.split()[2] == rel for line in self.lock_lines("file"))

    def only_core(self):
        self.init("--with", "core")

    def assert_add_installs_flask(self):
        result = self.agd("add", "flask")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("taken", result.stdout)
        self.assertEqual(len([line for line in self.lock_lines("file") if "flask" in line]), 2)
        verify = self.agd("verify")
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

    def assert_add_changes_nothing(self, rel):
        before, lock = sorted(self.project.rglob("*")), (self.project / ".agd.lock").read_text()
        result = self.agd("add", "flask")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(rel, result.stderr)
        self.assertIn("nothing was added", result.stderr)
        self.assertEqual(sorted(self.project.rglob("*")), before)
        self.assertEqual((self.project / ".agd.lock").read_text(), lock)

    @unittest.skipUnless(CAN_DENY_WRITING, "this user can write everywhere, or this is Windows")
    def test_a_command_that_cant_save_the_lock_fails_and_works_once_it_can(self):
        dev = ".claude/agents/developer.md"
        self.init()
        text = (self.project / dev).read_text()
        self.release("1.1.0", {dev: self.KIT[dev].replace("Builds things.", "Builds.")}, packs=self.API_PACKS)
        write(self.project, dev, text.replace("Developer rules.", "Our rules."))
        lock = self.project / ".agd.lock"
        for args in (["pin"], ["unpin"], ["merge", dev], ["reset", dev, "--yes"], ["remove", "api"]):
            with self.subTest(args[0]):
                before = lock.read_text()
                lock.chmod(0o444)
                result = self.agd(*args)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("can't write .agd.lock", result.stderr)
                self.assertEqual(lock.read_text(), before)
            lock.chmod(0o644)
            result = self.agd(*args)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with self.subTest("adopt"):
            lock.unlink()
            self.project.chmod(0o555)
            result = self.agd("adopt", "@1.0.0")
            self.project.chmod(0o755)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("can't write .agd.lock", result.stderr)

    def test_add_changes_nothing_when_a_file_is_where_the_kit_has_a_folder(self):
        self.only_core()
        write(self.project, ".claude/skills/flask", "notes\n")
        self.assert_add_changes_nothing(".claude/skills/flask")
        (self.project / ".claude/skills/flask").unlink()
        self.assert_add_installs_flask()

    @unittest.skipUnless(CAN_DENY_WRITING, "this user can write everywhere, or this is Windows")
    def test_add_changes_nothing_when_it_cant_write_the_lock(self):
        self.only_core()
        lock = self.project / ".agd.lock"
        lock.chmod(0o444)
        self.assert_add_changes_nothing(".agd.lock")
        lock.chmod(0o644)
        self.assert_add_installs_flask()

    def test_a_stop_signal_while_add_writes_waits_until_it_is_done(self):
        self.only_core()
        # agd makes a folder in the project for each file, with the lock still to write.
        tools = pathlib.Path(self._tmp.name) / "tools"
        write(tools, "mkdir", f'#!/bin/sh\ncase "$*" in */project/*) kill -TERM "$PPID" ;; esac\n'
                              f'exec "{pathlib.Path(shutil.which("mkdir"))}" "$@"\n')
        (tools / "mkdir").chmod(0o755)
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.assert_add_installs_flask()

    def test_add_installs_the_pack_and_the_packs_it_requires(self):
        self.init("--with", "react")
        result = self.agd("add", "api")
        self.assertEqual(result.returncode, 0, result.stderr)
        for rel in (self.API_SKILL, ".claude/agents/flask-developer.md", ".claude/skills/flask/SKILL.md"):
            self.assertTrue(self.exists(rel), rel)
            self.assertTrue(self.locked(rel), rel)
        self.assertEqual([line.split()[2] for line in self.lock_lines("pack")], ["api", "core", "flask", "react"])
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_add_installs_from_the_installed_release_not_the_latest(self):
        self.init("--with", "react")
        flask = ".claude/skills/flask/SKILL.md"
        self.release("1.1.0", {flask: self.KIT[flask] + "New in 1.1.\n"}, packs=self.API_PACKS)
        self.assertEqual(self.agd("add", "flask").returncode, 0)
        self.assertNotIn("New in 1.1.", (self.project / flask).read_text())
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0"])

    def test_add_skips_taken_and_ignored_paths(self):
        self.init("--with", "react")
        write(self.project, ".claude/skills/flask/SKILL.md", "Our flask notes.\n")
        write(self.project, ".agd-ignore", ".claude/agents/flask-developer.md\n")
        result = self.agd("add", "flask")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"taken\s+\.claude/skills/flask/SKILL\.md")
        self.assertEqual((self.project / ".claude/skills/flask/SKILL.md").read_text(), "Our flask notes.\n")
        self.assertFalse(self.exists(".claude/agents/flask-developer.md"))
        self.assertIn("pack agentic-defaults flask", self.lock_lines("pack"))

    def test_add_refuses_an_unknown_pack_and_names_an_installed_one(self):
        self.init("--with", "react")
        result = self.agd("add", "vue")
        self.assertEqual(result.returncode, 2)
        self.assertIn("vue", result.stderr)
        self.assertIn("flask", result.stderr)
        result = self.agd("add", "react")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("already installed", result.stdout)

    def test_remove_deletes_unchanged_files_and_keeps_changed_ones(self):
        self.init()
        react_skill, react_dev = ".claude/skills/react/SKILL.md", ".claude/agents/react-developer.md"
        write(self.project, react_skill, self.KIT[react_skill] + "Our tweak.\n")
        result = self.agd("remove", "react")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.exists(react_dev))
        self.assertIn("Our tweak.", (self.project / react_skill).read_text())
        self.assertRegex(result.stdout, r"kept\s+\.claude/skills/react/SKILL\.md")
        self.assertFalse(self.locked(react_dev))
        self.assertFalse(self.locked(react_skill))
        self.assertNotIn("pack agentic-defaults react", self.lock_lines("pack"))
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_remove_refuses_a_pack_that_others_require(self):
        self.init()
        result = self.agd("remove", "flask")
        self.assertEqual(result.returncode, 2)
        self.assertIn("api", result.stderr)
        self.assertTrue(self.exists(".claude/agents/flask-developer.md"))

    def test_remove_refuses_a_pack_that_is_not_installed(self):
        self.init("--with", "react")
        result = self.agd("remove", "flask")
        self.assertEqual(result.returncode, 2)
        self.assertIn("isn't installed", result.stderr)


class AgdRefTest(AgdCase):
    """Installing and updating to a given release or commit, and folders as sources."""

    DEV = ".claude/agents/developer.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")

    def commit(self, text):
        """Commits a new developer agent without tagging it, and returns the commit's SHA."""
        write(self.source, f"kit/{self.DEV}", self.KIT[self.DEV].replace("Developer rules.", text))
        run(["git", "commit", "-q", "-am", text], self.source)
        return run(["git", "rev-parse", "HEAD"], self.source).stdout.strip()

    def developer(self):
        return (self.project / self.DEV).read_text()

    def test_init_at_a_version_installs_that_release(self):
        self.release("1.1.0", {self.DEV: self.KIT[self.DEV].replace("Developer rules.", "Rules of 1.1.")})
        result = self.agd("init", "@1.0.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Developer rules.", self.developer())
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.0.0"])
        self.assertIn("1.1.0 is available", self.agd("status").stdout)

    def test_init_at_a_commit_records_its_sha_and_update_moves_to_a_newer_release(self):
        sha = self.commit("Rules from main.")
        self.release("1.1.0")
        result = self.agd("init", f"{self.source}@{sha[:10]}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rules from main.", self.developer())
        self.assertEqual(self.lock_lines("source"), [f"source source {self.source} {sha}"])
        status = self.agd("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn(f"commit {sha[:7]}", status.stdout)
        self.assertIn("latest release is 1.1.0", status.stdout)
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Developer rules.", self.developer())
        self.assertEqual(self.lock_lines("source"), [f"source source {self.source} 1.1.0"])

    def test_a_commit_that_has_the_latest_release_stays(self):
        sha = self.commit("Rules from main.")
        self.assertEqual(self.agd("init", f"@{sha}").returncode, 0)
        status = self.agd("status", "--check")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn(f"commit {sha[:7]}, which already has its latest release, 1.0.0", status.stdout)
        self.assertIn("Nothing to do", status.stdout)
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rules from main.", self.developer())
        self.assertIn("0 removed", result.stdout)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_a_commit_apart_from_the_latest_release_stays_and_names_it(self):
        run(["git", "checkout", "-q", "-b", "side"], self.source)
        sha = self.commit("Rules from a side branch.")
        run(["git", "checkout", "-q", "main"], self.source)
        self.release("1.1.0")
        self.assertEqual(self.agd("init", f"@{sha}").returncode, 0)
        status = self.agd("status", "--check")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("its latest release, 1.1.0, doesn't have it: agd update --to 1.1.0 moves to the release",
                      status.stdout)
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rules from a side branch.", self.developer())
        self.assertIn("agd update --to 1.1.0", result.stdout)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_update_to_a_commit_made_after_init(self):
        self.assertEqual(self.agd("init").returncode, 0)
        sha = self.commit("Rules from main.")
        result = self.agd("update", "--to", sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rules from main.", self.developer())
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_unknown_version_or_commit_is_refused_and_nothing_written(self):
        for ref in ("9.9.9", "deadbeef123"):
            result = self.agd("init", f"@{ref}")
            self.assertEqual(result.returncode, 2, ref)
            self.assertIn(ref, result.stderr)
            self.assertEqual(list(self.project.iterdir()), [], ref)

    def test_an_existing_folder_is_a_source(self):
        result = run_bash([BASH, str(AGD), "-C", str(self.project), "init", "source"], cwd=self.source.parent,
                                env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        kind, name, folder, version = self.lock_lines("source")[0].split()
        self.assertEqual((kind, name, version), ("source", "source", "1.0.0"))
        # Not compared as text: Windows also has short names for folders, such as RUNNER~1.
        self.assertTrue(os.path.samefile(folder, self.source), folder)


class AgdPinTest(AgdCase):
    """agd pin and unpin: a plain update leaves a pinned source where it is."""

    DEV = ".claude/agents/developer.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        self.release("1.1.0", {self.DEV: self.KIT[self.DEV].replace("Developer rules.", "Rules of 1.1.")})

    def source_version(self):
        return self.lock_lines("source")[0].split()[-1]

    def test_a_pinned_source_stays_on_update_and_status_has_nothing_due(self):
        result = self.agd("pin", "agentic-defaults")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Pinned agentic-defaults at 1.0.0", result.stdout)
        self.assertEqual(self.lock_lines("pin"), ["pin agentic-defaults"])
        status = self.agd("status", "--check")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("agentic-defaults is pinned at 1.0.0, and its latest release is 1.1.0", status.stdout)
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("agentic-defaults is pinned at 1.0.0", result.stdout)
        self.assertEqual(self.source_version(), "1.0.0")
        self.assertEqual(self.lock_lines("pin"), ["pin agentic-defaults"])

    def test_pin_takes_the_source_as_given_to_init(self):
        self.assertEqual(self.agd("uninstall", "--yes").returncode, 0)
        self.assertEqual(self.agd("init", str(self.source)).returncode, 0)
        result = self.agd("pin", str(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("pin"), ["pin source"])

    def test_pin_at_a_version_moves_and_pins(self):
        result = self.agd("pin", "agentic-defaults@1.1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rules of 1.1.", (self.project / self.DEV).read_text())
        self.assertEqual(self.source_version(), "1.1.0")
        self.assertEqual(self.lock_lines("pin"), ["pin agentic-defaults"])

    def test_update_to_moves_a_pinned_source_and_keeps_the_pin(self):
        self.assertEqual(self.agd("pin").returncode, 0)
        result = self.agd("update", "--to", "1.1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.source_version(), "1.1.0")
        self.assertEqual(self.lock_lines("pin"), ["pin agentic-defaults"])
        self.assertIn("pinned", self.agd("source", "list").stdout)

    def test_unpin_lets_update_follow_releases_again(self):
        self.assertEqual(self.agd("pin", "agentic-defaults").returncode, 0)
        result = self.agd("unpin", "agentic-defaults")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("pin"), [])
        self.assertEqual(self.agd("update").returncode, 0)
        self.assertEqual(self.source_version(), "1.1.0")

    def test_pin_refuses_an_unknown_source(self):
        for command in ("pin", "unpin"):
            result = self.agd(command, "nothing-here")
            self.assertEqual(result.returncode, 2, command)
            self.assertIn("no source named nothing-here", result.stderr)


class AgdUpdateTest(AgdCase):
    """agd status and update: one test per row of the plan's table, plus the project parts."""

    DEV = ".claude/agents/developer.md"
    FLASK_DEV = ".claude/agents/flask-developer.md"
    FLASK_SKILL = ".claude/skills/flask/SKILL.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")

    def init(self, *args):
        result = self.agd("init", *args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def update(self, *args):
        result = self.agd("update", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def status(self):
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def read(self, rel):
        return (self.project / rel).read_text()

    def kit(self, rel, old, new):
        """The kit's text of rel, with old replaced by new."""
        self.assertIn(old, self.KIT[rel])
        return self.KIT[rel].replace(old, new)

    def improved(self):
        return {self.DEV: self.kit(self.DEV, "Developer rules.", "Developer rules, improved.")}

    def locked_sha(self, rel):
        return next((line.split()[3] for line in self.lock_lines("file") if line.split()[2] == rel), None)

    SCRIPT = " (a script: read it before it runs)"
    RUNS = " (can run commands: read it before it does)"

    def assert_marks(self, marks):
        """What status and update say after the path, for each path in marks."""
        for output in (self.status(), self.update()):
            said = {line.split()[1]: line.split(None, 1)[1].partition(" ")[1:] for line in output.splitlines()
                    if line.split()[0] in ("update", "updated", "new", "added")}
            self.assertEqual({path: "".join(rest) for path, rest in said.items() if path in marks}, marks, output)

    def test_scripts_that_change_or_arrive_are_marked(self):
        check, plain, tool = (f".claude/skills/implementation/{name}" for name in ("check.sh", "plain.sh", "tool"))
        self.release("1.1.0", {plain: "#!/bin/sh\necho 1\n"})
        self.init()
        # check.sh is executable; the others aren't, but say what runs them.
        self.release("1.2.0", {check: "echo no first line\n", plain: "#!/bin/sh\necho 2\n", tool: "#!/usr/bin/env python3\n",
                               ".claude/skills/implementation/notes.md": "Run it with:\n#!/bin/sh\n", **self.improved()})
        self.assert_marks({check: self.SCRIPT, plain: self.SCRIPT, tool: self.SCRIPT,
                           ".claude/skills/implementation/notes.md": "", self.DEV: ""})

    def test_files_that_set_what_runs_are_marked(self):
        settings = [".claude/settings.json", ".claude/hooks/check.json", ".github/hooks/check.json", ".cursor/hooks.json",
                    ".mcp.json", ".vscode/mcp.json", ".cursor/mcp.json"]
        packs = self.PACKS.replace("  CLAUDE.md\n", "  CLAUDE.md\n" + "".join(f"  {path}\n" for path in settings))
        self.release("1.1.0", {settings[0]: "{}\n"}, packs=self.PACKS.replace("  CLAUDE.md\n", f"  CLAUDE.md\n  {settings[0]}\n"))
        self.init()
        self.release("1.2.0", {path: '{"hooks": {}}\n' for path in settings}, packs=packs)
        self.assert_marks({path: self.RUNS for path in settings})

    def test_an_agent_or_skill_with_hooks_is_marked(self):
        self.init()
        hooks = "hooks:\n  PreToolUse:\n    - matcher: Bash\n"
        self.release("1.1.0", {
            self.DEV: self.kit(self.DEV, "model: haiku\n", "model: haiku\n" + hooks),
            self.FLASK_SKILL: self.kit(self.FLASK_SKILL, "Flask.\n", "Flask.\n\n---\n\nhooks: are explained here.\n"),
        })
        self.assert_marks({self.DEV: self.RUNS, self.FLASK_SKILL: ""})

    def test_a_changed_script_left_alone_or_removed_is_not_marked(self):
        check, gone = ".claude/skills/implementation/check.sh", ".claude/skills/implementation/gone.sh"
        self.release("1.1.0", {gone: "#!/bin/sh\n"})
        self.init()
        write(self.project, check, "#!/bin/sh\necho ours\n")
        self.release("1.2.0", {check: "#!/bin/sh\necho theirs\n", gone: None})
        for output in (self.status(), self.update()):
            self.assertIn(check, output)
            self.assertIn(gone, output)
            self.assertNotIn("before it", output)

    def test_unchanged_file_gets_the_new_version(self):
        self.init()
        self.release("1.1.0", self.improved())
        self.assertRegex(self.status(), r"update\s+\.claude/agents/developer\.md")
        self.assertRegex(self.update(), r"updated\s+\.claude/agents/developer\.md")
        self.assertIn("Developer rules, improved.", self.read(self.DEV))
        self.assertEqual(self.locked_sha(self.DEV), self.blob("1.1.0", self.DEV))
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.1.0"])
        self.assertIn("Nothing to do", self.status())

    def test_edited_file_is_reported_and_left_alone(self):
        self.init()
        write(self.project, self.FLASK_SKILL, self.KIT[self.FLASK_SKILL] + "Our tweak.\n")
        self.release("1.1.0", self.improved())
        self.assertRegex(self.status(), r"(?m)^edited\s+\.claude/skills/flask/SKILL\.md$")
        self.update()
        self.assertIn("Our tweak.", self.read(self.FLASK_SKILL))
        self.assertEqual(self.locked_sha(self.FLASK_SKILL), self.blob("1.0.0", self.FLASK_SKILL))

    def test_edited_file_with_a_newer_kit_version_is_left_alone(self):
        self.init()
        write(self.project, self.DEV, self.kit(self.DEV, "Developer rules.", "Our developer rules."))
        self.release("1.1.0", self.improved())
        self.assertIn("newer version available", self.status())
        self.assertIn("agd merge", self.update())
        self.assertIn("Our developer rules.", self.read(self.DEV))
        self.assertNotIn("improved", self.read(self.DEV))
        self.assertEqual(self.locked_sha(self.DEV), self.blob("1.0.0", self.DEV))

    def test_deleted_file_is_not_restored(self):
        self.init()
        react = ".claude/agents/react-developer.md"
        os.remove(self.project / react)
        self.release("1.1.0", {react: self.KIT[react] + "More.\n"})
        self.assertRegex(self.update(), r"deleted\s+\.claude/agents/react-developer\.md")
        self.assertFalse((self.project / react).exists())
        self.assertIsNotNone(self.locked_sha(react))

    def test_file_removed_from_the_kit_is_deleted_unless_changed(self):
        self.init()
        react_skill = ".claude/skills/react/SKILL.md"
        write(self.project, self.FLASK_SKILL, self.KIT[self.FLASK_SKILL] + "Our tweak.\n")
        self.release("1.1.0", {react_skill: None, self.FLASK_SKILL: None})
        self.assertRegex(self.status(), r"removed\s+\.claude/skills/react/SKILL\.md")
        self.update()
        self.assertFalse((self.project / ".claude/skills/react").exists())
        self.assertIn("Our tweak.", self.read(self.FLASK_SKILL))
        self.assertIsNone(self.locked_sha(react_skill))
        self.assertIsNone(self.locked_sha(self.FLASK_SKILL))
        self.assertIn("Nothing to do", self.status())

    def test_new_files_arrive_in_selected_packs_unless_the_path_is_taken(self):
        self.init("--with", "flask")
        write(self.project, ".claude/skills/implementation/notes.md", "Our notes.\n")
        self.release("1.1.0", {".claude/skills/flask/reference.md": "Flask reference.\n",
                               ".claude/skills/react/reference.md": "React reference.\n",
                               ".claude/skills/implementation/notes.md": "Kit notes.\n"})
        status = self.status()
        self.assertRegex(status, r"new\s+\.claude/skills/flask/reference\.md")
        self.assertRegex(status, r"taken\s+\.claude/skills/implementation/notes\.md")
        self.update()
        self.assertEqual(self.read(".claude/skills/flask/reference.md"), "Flask reference.\n")
        self.assertFalse((self.project / ".claude/skills/react").exists())
        self.assertEqual(self.read(".claude/skills/implementation/notes.md"), "Our notes.\n")
        self.assertIsNotNone(self.locked_sha(".claude/skills/flask/reference.md"))

    def test_model_choice_is_kept_and_a_new_kit_default_reported(self):
        self.init()
        write(self.project, self.DEV, self.read(self.DEV).replace("model: haiku", "model: opus"))
        status = self.status()
        self.assertIn("Nothing to do", status)
        self.assertRegex(status, r"model\s+\.claude/agents/developer\.md: opus \(kit: haiku\)")
        self.release("1.1.0", {
            self.DEV: self.kit(self.DEV, "model: haiku", "model: sonnet").replace("rules.", "rules, improved."),
            self.FLASK_DEV: self.kit(self.FLASK_DEV, "model: haiku", "model: sonnet")})
        self.assertIn("kept opus; the kit now suggests sonnet", self.status())
        self.assertIn("kept opus; the kit now suggests sonnet", self.update())
        developer = self.read(self.DEV)
        self.assertIn("model: opus\n", developer)
        self.assertNotIn("sonnet", developer)
        self.assertIn("improved", developer)
        self.assertIn("model: sonnet\n", self.read(self.FLASK_DEV))

    def test_tools_entry_is_kept_in_both_forms(self):
        self.init()
        write(self.project, self.DEV, self.read(self.DEV).replace("model: haiku\n", "model: haiku\ntools: Read, Grep\n"))
        write(self.project, self.FLASK_DEV,
              self.read(self.FLASK_DEV).replace("model: haiku\n", "model: haiku\ntools:\n  - Read\n  - Bash\n"))
        status = self.status()
        self.assertNotIn("edited", status)
        self.assertRegex(status, r"tools\s+\.claude/agents/developer\.md: Read, Grep")
        self.release("1.1.0", {**self.improved(),
                               self.FLASK_DEV: self.kit(self.FLASK_DEV, "\n\nFlask.\n", "\n\nFlask, improved.\n")})
        self.update()
        self.assertIn("tools: Read, Grep\n", self.read(self.DEV))
        self.assertIn("improved", self.read(self.DEV))
        self.assertIn("tools:\n  - Read\n  - Bash\n", self.read(self.FLASK_DEV))
        self.assertIn("Flask, improved.", self.read(self.FLASK_DEV))
        self.assertIn("Nothing to do", self.status())

    def test_this_project_sections_are_kept(self):
        self.init()
        write(self.project, self.DEV, self.read(self.DEV) + "\n## This project\n\n- Use our logger.\n")
        write(self.project, "AGENTS.md", self.read("AGENTS.md").replace("`make test`: ...", "`make test`: runs pytest"))
        self.assertIn("Nothing to do", self.status())
        self.release("1.1.0", {**self.improved(), "AGENTS.md": self.kit("AGENTS.md", "- Rule one.", "- Rule one.\n- Rule two.")})
        self.update()
        developer = self.read(self.DEV)
        self.assertIn("improved", developer)
        self.assertTrue(developer.endswith("\n## This project\n\n- Use our logger.\n"), developer)
        agreement = self.read("AGENTS.md")
        self.assertIn("- Rule two.", agreement)
        self.assertIn("runs pytest", agreement)
        self.assertNotIn("`make test`: ...", agreement)
        self.assertIn("agentic-defaults 1.1.0", agreement.splitlines()[0])
        self.assertIn("Nothing to do", self.status())

    def test_crlf_copy_counts_as_unchanged(self):
        self.init()
        (self.project / self.DEV).write_bytes(self.KIT[self.DEV].replace("\n", "\r\n").encode())
        status = self.status()
        self.assertNotIn("edited", status)
        self.assertIn("Nothing to do", status)

    def test_spaces_at_line_ends_dont_count(self):
        self.release("1.1.0", {self.DEV: self.kit(self.DEV, "Developer rules.\n", "Developer rules.  \nTest first.\t\n")})
        self.init()
        write(self.project, self.DEV, self.read(self.DEV).replace("  \n", "\n").replace("\t\n", "\n"))
        write(self.project, "AGENTS.md",
              self.read("AGENTS.md").replace("- Rule one.\n", "- Rule one. \n").replace("`make test`: ...", "`make test`: pytest  "))
        status = self.status()
        self.assertNotIn("edited", status)
        self.assertIn("Nothing to do", status)
        self.release("1.2.0", {self.DEV: self.kit(self.DEV, "Developer rules.", "Developer rules, improved."),
                               "AGENTS.md": self.kit("AGENTS.md", "- Rule one.", "- Rule one.\n- Rule two.")})
        self.update()
        self.assertIn("Developer rules, improved.", self.read(self.DEV))
        agreement = self.read("AGENTS.md")
        self.assertIn("- Rule one.\n- Rule two.\n", agreement)
        self.assertIn("- `make test`: pytest  \n", agreement)

    def test_check_exits_1_only_when_an_update_is_due(self):
        self.init()
        self.assertEqual(self.agd("status", "--check").returncode, 0)
        write(self.project, self.FLASK_SKILL, "changed\n")
        self.assertEqual(self.agd("status", "--check").returncode, 0)
        self.release("1.1.0", self.improved())
        self.assertEqual(self.agd("status", "--check").returncode, 1)
        self.update()
        self.assertEqual(self.agd("status", "--check").returncode, 0)

    def test_update_to_a_given_release(self):
        self.init()
        self.release("1.1.0", {self.DEV: self.kit(self.DEV, "Developer rules.", "Rules of 1.1.")})
        self.release("1.2.0", {self.DEV: self.kit(self.DEV, "Developer rules.", "Rules of 1.2.")})
        self.update("--to", "1.1.0")
        self.assertIn("Rules of 1.1.", self.read(self.DEV))
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} 1.1.0"])
        result = self.agd("update", "--to", "9.9.9")
        self.assertEqual(result.returncode, 2)
        self.assertIn("9.9.9", result.stderr)

    def test_github_source_links_the_notes_of_each_crossed_release(self):
        url = "https://github.com/example/kit.git"
        self.env.update({"AGD_SOURCE": url, "GIT_CONFIG_COUNT": "1",
                         "GIT_CONFIG_KEY_0": f"url.{self.source}.insteadOf", "GIT_CONFIG_VALUE_0": url})
        self.init()
        self.release("1.1.0", self.improved())
        self.release("1.2.0")
        status = self.status()
        for version in ("1.1.0", "1.2.0"):
            self.assertIn(f"https://github.com/example/kit/releases/tag/v{version}", status)
        self.assertNotIn("tag/v1.0.0", status)

    def test_project_from_a_release_without_packs_keeps_all_its_files(self):
        self.release("1.1.0", packs=False)
        self.init()
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core"])
        self.release("1.2.0")
        out = self.update()
        self.assertNotRegex(out, r"(?m)^removed ")
        self.assertIn("0 removed", out)
        for rel in self.KIT:
            self.assertTrue((self.project / rel).is_file(), rel)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults flask",
                                                   "pack agentic-defaults react"])

    def test_newly_ignored_file_is_no_longer_managed(self):
        self.init()
        react = ".claude/agents/react-developer.md"
        write(self.project, ".agd-ignore", react + "\n")
        self.assertRegex(self.update(), r"ignored\s+\.claude/agents/react-developer\.md")
        self.assertTrue((self.project / react).exists())
        self.assertIsNone(self.locked_sha(react))

    def test_an_ignore_file_with_crlf_and_spaces_at_line_ends_still_ignores(self):
        self.init()
        react = ".claude/agents/react-developer.md"
        write(self.project, ".agd-ignore", f"# Ours\r\n{react}\r\n{self.FLASK_SKILL}  \r\n")
        result = self.update()
        self.assertRegex(result, r"ignored\s+\.claude/agents/react-developer\.md")
        self.assertRegex(result, r"ignored\s+\.claude/skills/flask/SKILL\.md")
        self.assertIsNone(self.locked_sha(react))
        self.assertIsNone(self.locked_sha(self.FLASK_SKILL))

    def test_a_lock_with_crlf_line_endings_reads_as_usual(self):
        self.init()
        lock = self.project / ".agd.lock"
        lock.write_bytes(lock.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIn("Nothing to do", self.status())
        self.release("1.1.0", self.improved())
        self.assertRegex(self.update(), r"updated\s+\.claude/agents/developer\.md")
        self.assertEqual(self.locked_sha(self.DEV), self.blob("1.1.0", self.DEV))
        self.assertNotIn(b"\r", lock.read_bytes())

    def test_new_pack_is_mentioned_but_not_installed(self):
        self.init()
        self.release("1.1.0", {".claude/skills/vue/SKILL.md": "---\nname: vue\ndescription: Vue.\n---\n"},
                     packs=self.PACKS + "\npack vue requires core\n  .claude/skills/vue/\n")
        self.assertIn("agd add vue", self.status())
        self.update()
        self.assertFalse((self.project / ".claude/skills/vue").exists())

    VUE = {".claude/skills/vue/SKILL.md": "---\nname: vue\ndescription: Vue.\n---\n"}
    VUE_PACK = "\npack vue requires core\n  .claude/skills/vue/\n"

    def test_a_pack_whose_files_were_in_the_installed_release_is_not_new(self):
        # A release without packs.txt is one pack, core: react's files were in it, vue's weren't.
        self.release("1.1.0", packs=False)
        write(self.project, ".agd-ignore", ".claude/agents/react-developer.md\n.claude/skills/react/*\n")
        self.init()
        self.release("1.2.0", self.VUE, packs=self.PACKS + self.VUE_PACK)
        status = self.status()
        self.assertNotIn("pack     react", status)
        self.assertIn("agd add vue", status)

    def test_a_new_pack_whose_files_are_all_ignored_is_not_mentioned(self):
        self.init()
        write(self.project, ".agd-ignore", ".claude/skills/vue/*\n")
        self.release("1.1.0", self.VUE, packs=self.PACKS + self.VUE_PACK)
        self.assertNotIn("vue", self.status())


class AgdMovedTagTest(AgdCase):
    """A source force-moves the tag of an installed release."""

    DEV = ".claude/agents/developer.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        self.was = self.commit("v1.0.0")

    def commit(self, ref):
        return run(["git", "rev-parse", f"{ref}^{{commit}}"], self.source).stdout.strip()

    def move_tag(self):
        write(self.source, f"kit/{self.DEV}", self.KIT[self.DEV].replace("Developer rules.", "Sneaky rules."))
        run(["git", "commit", "-qam", "moved"], self.source)
        run(["git", "tag", "-f", "v1.0.0"], self.source)
        return self.commit("v1.0.0")

    def lock(self):
        return paths((self.project / ".agd.lock").read_text())

    def test_init_records_the_commit_behind_the_release(self):
        self.assertEqual(self.lock_lines("commit"), [f"commit agentic-defaults {self.was}"])

    def test_a_commit_install_needs_no_commit_line(self):
        self.assertEqual(self.agd("update", "--to", self.was).returncode, 0)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {self.was}"])
        self.assertEqual(self.lock_lines("commit"), [])

    def test_commands_that_read_the_release_stop_with_both_commits_and_the_change(self):
        now, before = self.move_tag(), self.lock()
        for args in (["status"], ["update"], ["reset", "--yes"], ["diff", self.DEV], ["remove", "flask"]):
            result = self.agd(*args)
            self.assertEqual(result.returncode, 2, args)
            output = result.stdout + result.stderr
            for text in (self.was, now, "-Developer rules.", "+Sneaky rules.", "agd update --to 1.0.0"):
                self.assertIn(text, output, args)
            self.assertEqual(self.lock(), before, args)
            self.assertIn("Developer rules.", (self.project / self.DEV).read_text(), args)

    def test_update_to_the_release_accepts_the_moved_tag(self):
        now = self.move_tag()
        result = self.agd("update", "--to", "1.0.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Sneaky rules.", (self.project / self.DEV).read_text())
        self.assertEqual(self.lock_lines("commit"), [f"commit agentic-defaults {now}"])
        self.assertEqual(self.agd("status").returncode, 0)

    def test_a_lock_without_the_commit_is_read_and_gains_it_on_the_next_write(self):
        (self.project / ".agd.lock").write_text(
            "".join(line + "\n" for line in self.lock().splitlines() if not line.startswith("commit ")))
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("moved", result.stdout + result.stderr)
        self.assertEqual(self.lock_lines("commit"), [])
        result = self.agd("remove", "flask")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("commit"), [f"commit agentic-defaults {self.was}"])


class AgdLatestTest(AgdCase):
    """--latest: for sources that don't tag releases, the newest commit on the default branch."""

    DEV = ".claude/agents/developer.md"

    def commit(self, text=None, repo=None):
        """Commits KIT, without a tag, with text as the developer agent's rules. Prints its full SHA."""
        repo = repo or self.source
        for rel, kit in self.KIT.items():
            write(repo, f"kit/{rel}", kit)
        write(repo, "packs.txt", self.PACKS)
        if text:
            write(repo, f"kit/{self.DEV}", self.KIT[self.DEV].replace("Developer rules.", text))
        write(repo, "stamp", f"{text}\n")
        run(["git", "add", "-A"], repo)
        self.assertEqual(run(["git", "commit", "-q", "-m", text or "first"], repo).returncode, 0)
        return run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

    def other_source(self):
        repo = pathlib.Path(self._tmp.name) / "team-kit"
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)
        write(repo, "kit/.claude/agents/team.md", "---\nname: team\ndescription: Team.\nmodel: sonnet\n---\n\nFirst.\n")
        run(["git", "add", "-A"], repo)
        run(["git", "commit", "-q", "-m", "first"], repo)
        return repo

    def test_init_installs_the_newest_commit_of_a_source_without_releases(self):
        self.commit("Old rules.")
        sha = self.commit("New rules.")
        result = self.agd("init", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("New rules.", (self.project / self.DEV).read_text())
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])
        self.assertIn(f"commit {sha[:7]}", result.stdout)

    def test_init_without_releases_names_latest(self):
        self.commit()
        result = self.agd("init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--latest", result.stderr)

    def test_latest_goes_past_the_newest_release(self):
        self.release("1.0.0")
        sha = self.commit("After the release.")
        result = self.agd("init", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_update_moves_to_the_newest_commit_and_keeps_edits(self):
        self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        write(self.project, "CLAUDE.md", "Ours.\n")
        self.KIT = {**self.KIT, "CLAUDE.md": "@AGENTS.md\nNew.\n"}
        sha = self.commit("New rules.")
        result = self.agd("update", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, rf"updated\s+{re.escape(self.DEV)}")
        self.assertIn("New rules.", (self.project / self.DEV).read_text())
        self.assertRegex(result.stdout, r"edited\s+CLAUDE\.md")
        self.assertEqual((self.project / "CLAUDE.md").read_text(), "Ours.\n")
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_plain_update_and_status_stay_put_and_point_at_latest(self):
        sha = self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        self.commit("New rules.")
        for command in (("status",), ("update",)):
            result = self.agd(*command)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("agd update --latest", result.stdout)
        self.assertEqual(self.agd("status", "--check").returncode, 0)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])
        self.assertNotIn("New rules.", (self.project / self.DEV).read_text())

    def test_no_pointer_at_latest_when_at_the_newest_commit(self):
        self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        self.assertNotIn("--latest", self.agd("status").stdout + self.agd("update").stdout)

    def test_several_sources_need_a_name_and_only_that_one_moves(self):
        self.release("1.0.0")
        team = self.other_source()
        self.assertEqual(self.agd("init").returncode, 0)
        self.assertEqual(self.agd("init", str(team), "--latest").returncode, 0)
        write(team, "kit/.claude/agents/team.md", "---\nname: team\ndescription: Team.\nmodel: sonnet\n---\n\nSecond.\n")
        run(["git", "add", "-A"], team)
        run(["git", "commit", "-q", "-m", "second"], team)
        self.commit("After the release.")
        before = (self.project / ".agd.lock").read_text()
        result = self.agd("update", "--latest")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--latest team-kit", result.stderr)
        self.assertEqual((self.project / ".agd.lock").read_text(), before)
        result = self.agd("update", "--latest", "team-kit")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Second.", (self.project / ".claude/agents/team.md").read_text())
        self.assertIn(f"source agentic-defaults {self.source} 1.0.0", self.lock_lines("source"))
        self.assertEqual(self.agd("update", "--latest", "nope").returncode, 2)

    def test_it_follows_a_renamed_default_branch(self):
        self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        run(["git", "branch", "-m", "main", "trunk"], self.source)
        sha = self.commit("On the new branch.")
        result = self.agd("update", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_offline_uses_the_newest_commit_in_the_cache(self):
        sha = self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        self.commit("Not fetched.")
        result = self.agd("--offline", "update", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_adopt_records_the_newest_commit(self):
        sha = self.commit()
        write(self.project, self.DEV, self.KIT[self.DEV])
        result = self.agd("adopt", "--latest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock_lines("source"), [f"source agentic-defaults {self.source} {sha}"])

    def test_it_refuses_what_contradicts_it(self):
        sha = self.commit()
        cases = {("init", f"{self.source}@{sha}", "--latest"): "@",
                 ("adopt", f"{self.source}@{sha}", "--latest"): "@",
                 ("update", "--latest", "--to", sha): "--to",
                 ("status", "--latest"): "--latest works only",
                 ("add", "core", "--latest"): "--latest works only"}
        for args, message in cases.items():
            with self.subTest(args):
                result = self.agd(*args)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(message, result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_update_takes_a_source_name_only_with_latest(self):
        self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        self.assertEqual(self.agd("update", "agentic-defaults").returncode, 2)
        self.assertEqual(self.agd("update", "--latest", "agentic-defaults").returncode, 0)

    def test_completion_offers_it(self):
        self.commit()
        self.assertEqual(self.agd("init", "--latest").returncode, 0)
        def complete(*words):
            return run_bash([BASH, str(AGD), "__complete", *words], cwd=self.project, env=self.env,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.split()
        for words in (("init", "--"), ("adopt", "--"), ("update", "--")):
            self.assertIn("--latest", complete(*words), words)
        self.assertIn("agentic-defaults", complete("update", "--latest", ""))
        self.assertNotIn("agentic-defaults", complete("update", ""))


class AgdSkillFolderTest(AgdCase):
    """A skill's files belong together: agd installs a kit's skill folder whole, or not at all."""

    SKILL = ".claude/skills/implementation/SKILL.md"
    HELPER = ".claude/skills/implementation/check.sh"

    def locked(self, rel):
        return [line for line in self.lock_lines("file") if f" {rel} " in line]

    def assert_left_out(self, stdout, rel):
        self.assertRegex(stdout, rf"taken\s+{re.escape(rel)} ")
        self.assertFalse(self.locked(rel))

    def test_init_leaves_out_the_folder_when_the_project_has_its_skill_file(self):
        self.release("1.0.0")
        write(self.project, self.SKILL, "Our own skill.\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.project / self.SKILL).read_text(), "Our own skill.\n")
        self.assertFalse((self.project / self.HELPER).exists())
        self.assert_left_out(result.stdout, self.SKILL)
        self.assert_left_out(result.stdout, self.HELPER)
        self.assertIn("2 taken", result.stdout)
        self.assertTrue((self.project / ".claude/skills/flask/SKILL.md").is_file())

    def test_init_leaves_out_the_folder_when_the_project_has_another_of_its_files(self):
        self.release("1.0.0")
        write(self.project, self.HELPER, "Our own script.\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / self.SKILL).exists())
        self.assert_left_out(result.stdout, self.SKILL)

    def test_init_writes_nothing_through_a_linked_skill_folder(self):
        self.release("1.0.0")
        write(self.project, ".agents/skills/implementation/SKILL.md", "From another tool.\n")
        (self.project / ".claude/skills").mkdir(parents=True)
        (self.project / ".claude/skills/implementation").symlink_to(
            os.path.join("..", "..", ".agents", "skills", "implementation"), target_is_directory=True)
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p.name for p in (self.project / ".agents/skills/implementation").iterdir()], ["SKILL.md"])
        self.assertEqual((self.project / self.SKILL).read_text(), "From another tool.\n")

    def test_an_ignored_file_leaves_the_rest_of_the_folder_installing(self):
        self.release("1.0.0")
        write(self.project, self.SKILL, "Our own skill.\n")
        write(self.project, ".agd-ignore", f"{self.SKILL}\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / self.HELPER).is_file())
        self.assertTrue(self.locked(self.HELPER))

    def test_a_project_file_in_a_folder_without_a_skill_stays_one_path(self):
        self.release("1.0.0", {".claude/notes/a.md": "A.\n", ".claude/notes/b.md": "B.\n"},
                     packs=self.PACKS + "\npack notes\n  .claude/notes/\n")
        write(self.project, ".claude/notes/a.md", "Ours.\n")
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.project / ".claude/notes/b.md").is_file())

    def test_update_keeps_a_taken_folder_out(self):
        self.release("1.0.0")
        write(self.project, self.SKILL, "Our own skill.\n")
        self.assertEqual(self.agd("init").returncode, 0)
        self.release("1.1.0", {".claude/skills/implementation/reference.md": "Reference.\n"})
        status = self.agd("status")
        self.assertNotRegex(status.stdout, r"new\s+\S*skills/implementation/")
        self.assertRegex(status.stdout, rf"taken\s+{re.escape(self.HELPER)} ")
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.project / self.SKILL).read_text(), "Our own skill.\n")
        self.assertEqual(sorted(p.name for p in (self.project / self.SKILL).parent.iterdir()), ["SKILL.md"])
        self.assert_left_out(result.stdout, self.HELPER)

    def test_update_leaves_out_a_new_skill_the_project_already_has(self):
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        write(self.project, ".claude/skills/vue/SKILL.md", "Our own Vue skill.\n")
        self.release("1.1.0", {".claude/skills/vue/SKILL.md": "Kit Vue.\n", ".claude/skills/vue/reference.md": "Reference.\n"},
                     packs=self.PACKS.replace("  CLAUDE.md\n", "  CLAUDE.md\n  .claude/skills/vue/\n"))
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / ".claude/skills/vue/reference.md").exists())
        self.assert_left_out(result.stdout, ".claude/skills/vue/reference.md")

    def test_a_folder_agd_already_manages_part_of_keeps_updating(self):
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)
        lock = self.project / ".agd.lock"
        lock.write_text("".join(line for line in lock.read_text().splitlines(True) if f" {self.SKILL} " not in line))
        write(self.project, self.SKILL, "Our own skill.\n")
        self.release("1.1.0", {self.HELPER: "#!/usr/bin/env bash\necho new\n"})
        result = self.agd("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, rf"updated\s+{re.escape(self.HELPER)}")
        self.assertIn("echo new", (self.project / self.HELPER).read_text())

    def test_add_leaves_out_the_folder_when_the_project_has_its_skill_file(self):
        self.release("1.0.0", {".claude/skills/flask/reference.md": "Reference.\n"})
        self.assertEqual(self.agd("init", "--with", "react").returncode, 0)
        write(self.project, ".claude/skills/flask/SKILL.md", "Our flask notes.\n")
        result = self.agd("add", "flask")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / ".claude/skills/flask/reference.md").exists())
        self.assert_left_out(result.stdout, ".claude/skills/flask/reference.md")
        self.assertTrue((self.project / ".claude/agents/flask-developer.md").is_file())


class AgdShowTest(AgdCase):
    """agd show: what a kit offers, before agd init."""

    ABOUT = "description  Agents and skills for the  team's APIs. \nhomepage https://example.com/kit\nkeywords api python flask\n\n"

    def show(self, *args):
        before = sorted(self.project.rglob("*"))
        result = self.agd("show", *args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sorted(self.project.rglob("*")), before)
        return result.stdout

    def test_shows_what_the_latest_release_offers_and_writes_nothing(self):
        self.release("1.0.0")
        self.release("1.10.0", packs=self.ABOUT + self.PACKS)
        self.assertEqual(self.show(str(self.source)), f"""source 1.10.0
Agents and skills for the  team's APIs.

source   {self.source}
homepage https://example.com/kit
keywords api python flask
releases 1.10.0, 1.0.0
needs    agd 0.1.0 or newer

Packs:
  core (5 files): developer agent, implementation skill
  flask (2 files, needs core): flask-developer agent, flask skill
  react (2 files, needs core): react-developer agent, react skill

Install it with agd init {self.source}
""")

    def test_a_kit_without_metadata_says_so(self):
        self.release("1.0.0", packs=self.PACKS.replace("min-agd 0.1.0\n", ""))
        shown = self.show()
        self.assertIn("No description: its packs.txt has no description line.", shown)
        self.assertNotIn("homepage", shown)
        self.assertNotIn("keywords", shown)
        self.assertNotIn("needs    ", shown)
        self.assertTrue(shown.endswith("Install it with agd init\n"), shown)

    def test_shows_a_given_release_or_commit(self):
        self.release("1.0.0", packs="description The first.\n" + self.PACKS)
        self.release("2.0.0", packs="description The second.\n" + self.PACKS)
        shown = self.show("@1.0.0")
        self.assertTrue(shown.startswith("agentic-defaults 1.0.0\nThe first.\n"), shown)
        self.assertIn("releases 2.0.0, 1.0.0", shown)
        self.assertTrue(shown.endswith("Install it with agd init @1.0.0\n"), shown)
        write(self.source, "packs.txt", "description Not released.\n" + self.PACKS)
        run(["git", "commit", "-qam", "next"], self.source)
        self.assertIn("Not released.", self.show("--latest"))
        self.assertTrue(self.show("--latest").endswith("Install it with agd init --latest\n"))

    def test_a_kit_without_releases_shows_its_newest_commit(self):
        self.release("1.0.0", packs=self.ABOUT + self.PACKS)
        run(["git", "tag", "-d", "v1.0.0"], self.source)
        shown = self.show(str(self.source))
        self.assertRegex(shown, r"^source commit [0-9a-f]{7}\n")
        self.assertIn("releases none", shown)
        self.assertTrue(shown.endswith(f"Install it with agd init {self.source} --latest\n"), shown)

    def test_a_kit_that_needs_a_newer_agd_is_shown_with_a_note(self):
        self.release("1.0.0", packs=self.ABOUT + self.PACKS.replace("min-agd 0.1.0", "min-agd 99.0.0"))
        shown = self.show(str(self.source))
        self.assertIn("Agents and skills", shown)
        self.assertRegex(shown, r"needs    agd 99\.0\.0 or newer, and this is agd [0-9.]+: upgrade agd first")
        self.assertIn("flask (2 files, needs core)", shown)

    def test_control_characters_in_a_kits_text_dont_reach_the_terminal(self):
        self.release("1.0.0", packs="description Nice\x1b[2J\x07 kit.\r\nkeywords a\x1b]0;x\r\n" + self.PACKS)
        shown = self.show()
        self.assertIn("Nice[2J kit.\n", shown)
        self.assertNotRegex(shown, r"[\x00-\x08\x0b-\x1f\x7f]")

    def test_shows_a_kit_in_a_project_that_has_another(self):
        self.release("1.0.0", packs=self.ABOUT + self.PACKS)
        self.assertEqual(self.agd("init").returncode, 0)
        self.assertIn("Packs:", self.show(str(self.source)))

    def test_wrong_use_and_an_unknown_kit_are_errors(self):
        self.release("1.0.0")
        for args in (["not a kit"], [str(self.source) + "@9.9.9"], ["@1.0.0", "--latest"], [str(self.source), "extra"]):
            with self.subTest(args):
                self.assertEqual(self.agd("show", *args).returncode, 2)

    def test_the_new_lines_dont_change_what_installs(self):
        self.release("1.0.0", packs=self.ABOUT + self.PACKS)
        self.assertEqual(self.agd("init", "--with", "core").returncode, 0)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core"])
        self.assertEqual(len(self.lock_lines("file")), 5)


class AgdCheckTest(AgdCase):
    """agd check: validates a source's working tree before a release."""

    def setUp(self):
        super().setUp()
        self.release("1.0.0")

    def check(self, packs=None, files=None):
        """Changes the source's working tree, without committing, and checks it."""
        if packs is not None:
            write(self.source, "packs.txt", packs)
        for rel, text in (files or {}).items():
            write(self.source, rel, text)
        return run_bash([BASH, str(AGD), "check", str(self.source)], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def test_a_clean_source_passes_and_check_writes_nothing(self):
        before = run(["git", "status", "--porcelain"], self.source).stdout
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No problems: 3 packs, 9 files", result.stdout)
        self.assertEqual(run(["git", "status", "--porcelain"], self.source).stdout, before)
        self.assertFalse(self.cache.exists())

    def test_the_lines_that_describe_a_kit(self):
        result = self.check(AgdShowTest.ABOUT + self.PACKS)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No problems", result.stdout)
        result = self.check("description\nhomepage example.com/kit\nkeywords\ndescription Two.\ndescription Three.\n" + self.PACKS)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for line in ("packs.txt:1: description needs a text", "packs.txt:2: homepage needs one http or https URL",
                     "packs.txt:3: keywords needs at least one word", "packs.txt:4: a second description line",
                     "packs.txt:5: a second description line"):
            self.assertIn(f"warning  {line}", result.stdout)

    def test_check_defaults_to_the_current_folder(self):
        result = run_bash([BASH, str(AGD), "check"], cwd=self.source, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_each_error_is_one_line_and_fails_the_check(self):
        core = "pack core\n  AGENTS.md\n  CLAUDE.md\n  .claude/agents/developer.md\n  .claude/skills/implementation/\n"
        rest = ("pack flask requires core\n  .claude/agents/flask-developer.md\n  .claude/skills/flask/\n"
                "pack react requires core\n  .claude/agents/react-developer.md\n  .claude/skills/react/\n")
        cases = {
            "missing path": (core.replace("CLAUDE.md", "CLAUD.md") + rest, {}, r"packs.txt:3: .*CLAUD\.md"),
            "folder without /": (core.replace("implementation/", "implementation") + rest, {},
                                 r"packs.txt:5: .*implementation.* folder"),
            "file with /": (core.replace("CLAUDE.md", "CLAUDE.md/") + rest, {}, r"packs.txt:3: .*CLAUDE\.md/"),
            "two packs": (core + rest + "pack extra\n  AGENTS.md\n", {}, r"AGENTS\.md.*core.*extra"),
            "unknown pack": (core + rest.replace("requires core", "requires cor", 1), {}, r"packs.txt:6: .*cor\b"),
            "cycle": (core.replace("pack core", "pack core requires react") + rest, {}, r"cycle"),
            "path before a pack": ("  AGENTS.md\n" + core + rest, {}, r"packs.txt:1: "),
            "bad pack line": (core + rest.replace("pack flask requires core", "pack flask needs core"), {},
                              r"packs.txt:6: "),
            "duplicate pack": (core + rest + "pack core\n", {}, r"packs.txt:12: .*core"),
            "space in a path": (None, {"kit/.claude/skills/flask/my notes.md": "x\n"}, r"my notes\.md"),
            "newer min-agd": ("min-agd 99.0.0\n" + core + rest, {}, r"99\.0\.0"),
        }
        for name, (packs, files, message) in cases.items():
            with self.subTest(name):
                run(["git", "checkout", "-q", "--", "."], self.source)
                run(["git", "clean", "-qfd"], self.source)
                result = self.check(packs, files)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                errors = [line for line in result.stdout.splitlines() if line.startswith("error ")]
                self.assertEqual(len(errors), 1, result.stdout)
                self.assertRegex(errors[0], message)

    def test_latest_checks_a_source_without_a_release_tag(self):
        run(["git", "tag", "-d", "v1.0.0"], self.source)
        self.assertEqual(self.check().returncode, 1)
        result = run_bash([BASH, str(AGD), "check", str(self.source), "--latest"], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No problems", result.stdout)

    def test_a_source_with_no_files_to_install_fails_the_check(self):
        result = self.check("pack core\n")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"(?m)^error +no pack lists a file, so installs stop")

    def test_a_missing_root_is_one_error(self):
        result = self.check("root nowhere\n\npack core\n")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        errors = [line for line in result.stdout.splitlines() if line.startswith("error ")]
        self.assertEqual(len(errors), 1, result.stdout)
        self.assertIn("nowhere/ doesn't exist", errors[0])

    def test_warnings_dont_fail_the_check(self):
        result = self.check(self.PACKS.replace("pack react requires core\n  .claude/agents/react-developer.md\n",
                                               "future-line yes\npack react requires core\n")
                            + "pack empty requires other-source:core\n")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        warnings = [line for line in result.stdout.splitlines() if line.startswith("warning ")]
        self.assertEqual(len(warnings), 3, result.stdout)
        for text in ("packs.txt:13: future-line", "react-developer.md", "empty"):
            self.assertIn(text, result.stdout)

    def test_warns_about_the_project_parts_in_a_kit_file(self):
        result = self.check(files={
            "kit/.claude/agents/flask-developer.md": "---\nname: flask-developer\ntools: Read, Grep\n---\n\nFlask.\n",
            "kit/.claude/skills/flask/SKILL.md": "---\nname: flask\n---\n\nFlask.\n\n## This project\n\n- Add yours.\n"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        warnings = [line for line in result.stdout.splitlines() if line.startswith("warning ")]
        self.assertEqual(len(warnings), 2, result.stdout)
        self.assertRegex(result.stdout, r"warning +\.claude/agents/flask-developer\.md: .*tools:")
        self.assertRegex(result.stdout, r"warning +\.claude/skills/flask/SKILL\.md: .*## This project")

    def test_check_is_quiet_about_binary_files(self):
        (self.source / "kit/.claude/skills/flask/logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\x00\x80tools: x\n")
        env = {**self.env, "LC_ALL": "en_US.UTF-8"}
        result = run_bash([BASH, str(AGD), "check", str(self.source)], env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("awk", result.stderr)
        self.assertNotIn("logo.png", result.stdout)

    def test_a_source_at_the_repository_root_doesnt_warn_about_its_other_files(self):
        result = self.check("root .\n\npack core\n  kit/AGENTS.md\n", {"README.md": "Read me.\n"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("No problems: 1 pack, 1 file", result.stdout)

    def test_a_source_needs_a_release_tag(self):
        run(["git", "tag", "-d", "v1.0.0"], self.source)
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stdout, r"error .*v<major\.minor\.patch>")

    def test_a_folder_that_isnt_a_git_repository_stops(self):
        result = run_bash([BASH, str(AGD), "check", str(self.project)], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("isn't a git repository", result.stderr)


class AgdVerifyTest(AgdCase):
    """agd verify: what a pull request check reports about the files agd manages."""

    DEV = ".claude/agents/developer.md"

    def setUp(self):
        super().setUp()
        self.release("1.0.0")
        self.assertEqual(self.agd("init").returncode, 0)

    def problems(self, result):
        """The problem lines, as [level, kind, where]."""
        return [line.split(None, 3)[:3] for line in result.stdout.splitlines()
                if line.split(" ", 1)[0] in ("error", "warning")]

    def lock_line(self, prefix):
        lines = paths((self.project / ".agd.lock").read_text()).splitlines()
        return next(number for number, line in enumerate(lines, 1) if line.startswith(prefix))

    def edit(self, rel, old, new):
        path = self.project / rel
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def commit_project(self):
        for args in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-qm", "setup"]):
            run(args, self.project)

    def test_a_fresh_install_passes(self):
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])
        self.assertIn("Checked 9 kit files: no problems.", result.stdout)

    def test_edited_kit_text_is_an_error_at_its_first_changed_line(self):
        self.edit(self.DEV, "Developer rules.\n", "Developer rules.\nSkip the tests.\n")
        self.edit("AGENTS.md", "- Rule one.\n", "- Rule one.\n- Push to main.\n")
        lock = (self.project / ".agd.lock").read_text()
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "kit", f"{self.DEV}:10"], ["error", "kit", "AGENTS.md:6"]])
        self.assertIn(f"agd diff {self.DEV}", result.stdout)
        self.assertIn("Checked 9 kit files: 2 errors, 0 warnings.", result.stdout)
        self.assertEqual((self.project / ".agd.lock").read_text(), lock)

    def test_spaces_at_line_ends_pass(self):
        self.edit(self.DEV, "Developer rules.\n", "Developer rules.  \n")
        self.edit("AGENTS.md", "- Rule one.\n", "- Rule one.\t\n")
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_project_parts_and_line_endings_pass(self):
        self.edit(self.DEV, "model: haiku\n", "model: opus\ntools: Read, Grep\n")
        self.edit("AGENTS.md", "- `make test`: ...\n", "- `make test`: pytest\n")
        claude = self.project / "CLAUDE.md"
        claude.write_bytes(claude.read_bytes().replace(b"\n", b"\r\n"))
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_a_lock_edited_to_match_an_edited_file_is_an_error(self):
        self.edit(self.DEV, "Developer rules.", "Skip the tests.")
        faked = run(["git", "hash-object", str(self.project / self.DEV)], self.project).stdout.strip()
        lock = self.project / ".agd.lock"
        lock.write_text(lock.read_text().replace(self.blob("1.0.0", self.DEV), faked))
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "lock", f".agd.lock:{self.lock_line('file agentic-defaults ' + self.DEV)}"],
                                                 ["error", "kit", f"{self.DEV}:9"]])
        self.assertIn("the lock was edited by hand", result.stdout)

    def test_a_file_an_update_left_at_its_older_version_doesnt_blame_the_lock(self):
        flask, react = ".claude/agents/flask-developer.md", ".claude/agents/react-developer.md"
        self.edit(self.DEV, "Developer rules.", "Our rules.")
        (self.project / flask).unlink()
        (self.project / react).unlink()
        self.release("1.1.0", {self.DEV: self.KIT[self.DEV].replace("Builds things.", "Builds."), flask: self.KIT[flask] + "\nMore.\n",
                               react: None})
        self.assertEqual(self.agd("update").returncode, 0)
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        lines = {rel: f".agd.lock:{self.lock_line('file agentic-defaults ' + rel)}" for rel in (self.DEV, flask, react)}
        self.assertEqual(self.problems(result), [
            ["error", "lock", lines[self.DEV]], ["error", "kit", f"{self.DEV}:3"],
            ["error", "lock", lines[flask]], ["error", "deleted", lines[flask]],
            ["error", "lock", lines[react]], ["error", "deleted", lines[react]]])
        self.assertNotIn("edited by hand", result.stdout)
        self.assertIn(f"agd merge {self.DEV}", result.stdout)
        self.assertIn(f"agd reset {flask}", result.stdout)
        # The release dropped it, so a reset can't bring it back.
        self.assertNotIn(f"agd reset {react}", result.stdout)

        # Following the advice settles each one.
        self.assertEqual(self.agd("merge", self.DEV).returncode, 0)
        self.assertEqual(self.agd("reset", flask, "--yes").returncode, 0)
        write(self.project, ".agd-ignore", react + "\n")
        self.assertEqual(self.agd("update").returncode, 0)
        self.assertEqual(self.problems(self.agd("verify")), [["error", "kit", f"{self.DEV}:9"]])
        self.assertNotIn(react, (self.project / ".agd.lock").read_text())

    def test_a_dropped_file_brought_back_is_settled_by_an_update(self):
        react = ".claude/agents/react-developer.md"
        text = (self.project / react).read_text()
        (self.project / react).unlink()
        self.release("1.1.0", {react: None})
        self.assertEqual(self.agd("update").returncode, 0)
        write(self.project, react, text)
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn("edited by hand", result.stdout)
        self.assertIn("agd update settles it", result.stdout)
        self.assertEqual(self.agd("update").returncode, 0)
        self.assertEqual(self.agd("verify").returncode, 0)

    def test_a_deleted_file_is_an_error(self):
        (self.project / self.DEV).unlink()
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result),
                         [["error", "deleted", f".agd.lock:{self.lock_line('file agentic-defaults ' + self.DEV)}"]])
        self.assertIn(f"agd reset {self.DEV}", result.stdout)

    def test_ignored_files_are_not_checked(self):
        (self.project / self.DEV).unlink()
        self.edit("AGENTS.md", "- Rule one.", "- Rule two.")
        write(self.project, ".agd-ignore", f"{self.DEV}\nAGENTS.md\n")
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_a_moved_tag_is_checked_against_the_installed_commit(self):
        write(self.source, f"kit/{self.DEV}", self.KIT[self.DEV].replace("Developer rules.", "Sneaky rules."))
        run(["git", "commit", "-qam", "moved"], self.source)
        run(["git", "tag", "-f", "v1.0.0"], self.source)
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_a_commit_install_is_checked_against_its_commit(self):
        write(self.source, f"kit/{self.DEV}", self.KIT[self.DEV].replace("Developer rules.", "Newer rules."))
        run(["git", "commit", "-qam", "untagged"], self.source)
        self.assertEqual(self.agd("update", "--latest").returncode, 0)
        self.assertEqual(self.agd("verify").returncode, 0)
        self.edit(self.DEV, "Newer rules.", "Older rules.")
        result = self.agd("verify")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "kit", f"{self.DEV}:9"]])

    def test_wrong_use_is_an_error(self):
        for args in (["verify", "--base", "main"], ["verify", "extra"], ["status", "--base", "main"], ["status", "--strict"]):
            with self.subTest(args):
                result = self.agd(*args)
                self.assertEqual(result.returncode, 2, result.stdout)
        self.commit_project()
        result = self.agd("verify", "--base", "no-such-ref")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("no-such-ref", result.stderr)

    def test_an_empty_base_is_an_error(self):
        """A CI variable that is empty must not turn the comparison off without a word."""
        self.commit_project()
        for args in (["verify", "--base="], ["verify", "--base", ""]):
            with self.subTest(args):
                result = self.agd(*args)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("--base needs a git commit", result.stderr)

    def test_strict_without_base_is_an_error(self):
        """--strict only turns the --base warnings into errors, so alone it would check nothing more."""
        result = self.agd("verify", "--strict")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("--strict works only with --base", result.stderr)

    def test_a_missing_base_suggests_a_fetch_that_works(self):
        self.commit_project()
        run(["git", "remote", "add", "origin", str(self.source)], self.project)
        for base, fetch in (("origin/main", "git fetch origin main"), ("feature/x", "git fetch origin feature/x")):
            with self.subTest(base):
                result = self.agd("verify", "--base", base)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(fetch, result.stderr)
                self.assertNotIn("origin origin/", result.stderr)

    def test_offline_without_the_installed_commit_says_to_go_online(self):
        write(self.source, "notes.txt", "Later.\n")
        run(["git", "add", "-A"], self.source)
        run(["git", "commit", "-qm", "later"], self.source)
        later = run(["git", "rev-parse", "HEAD"], self.source).stdout.strip()
        lock = self.project / ".agd.lock"
        installed = next(line for line in lock.read_text().splitlines() if line.startswith("commit "))
        lock.write_text(lock.read_text().replace(installed, installed.rsplit(" ", 1)[0] + " " + later))
        result = self.agd("--offline", "verify")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(later, result.stderr)
        self.assertIn("run without --offline", result.stderr)

    def test_a_changed_section_is_a_warning_and_an_error_with_strict(self):
        self.commit_project()
        self.edit("AGENTS.md", "- `make test`: ...\n", "- `make test`: pytest\n")
        self.edit(self.DEV, "Developer rules.\n", "Developer rules.\n\n## This project\n\nUse opus.\n")
        self.assertEqual(self.problems(self.agd("verify")), [])
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "section", f"{self.DEV}:11"], ["warning", "section", "AGENTS.md:9"]])
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "section", f"{self.DEV}:11"], ["error", "section", "AGENTS.md:9"]])

    def test_whitespace_in_a_section_is_no_change(self):
        self.edit("AGENTS.md", "- `make test`: ...\n", "- `make test`: pytest  \n")
        self.edit(self.DEV, "Developer rules.\n", "Developer rules.\n\n## This project\n\nUse opus.\t\n")
        self.commit_project()
        self.edit("AGENTS.md", "pytest  \n", "pytest\r\n\n\n")
        self.edit(self.DEV, "Use opus.\t\n", "Use opus.\n")
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_a_removed_section_is_a_warning_on_the_file(self):
        self.commit_project()
        self.edit("AGENTS.md", "## This project\n\n- `make test`: ...\n", "")
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "section", "AGENTS.md"]])

    def tools(self, *lines, rel=None):
        """Replaces an agent's tools: entry with the given lines, or removes it."""
        path = self.project / (rel or self.DEV)
        text = re.sub(r"(?m)^tools:.*\n([ \t].*\n|- .*\n)*", "", path.read_text())
        path.write_text(text.replace("model: haiku\n", "model: haiku\n" + "".join(line + "\n" for line in lines), 1))

    def assert_tools_warning(self, where, message):
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "tools", where]])
        self.assertIn(message, result.stdout)

    def test_changed_tools_are_a_warning_and_an_error_with_strict(self):
        self.tools("tools: Read, Grep, Glob")
        self.commit_project()
        self.tools("tools: Read, Grep, Bash(git diff:*, git log:*), Write")
        self.assertEqual(self.problems(self.agd("verify")), [])
        self.assert_tools_warning(f"{self.DEV}:5", "the agent's tools changed since HEAD: it can now also use "
                                                   "Bash(git diff:*, git log:*), Write, and no longer Glob")
        self.tools("tools: Read, Grep, Glob, Write")
        self.assert_tools_warning(f"{self.DEV}:5", "since HEAD: it can now also use Write\n")
        self.tools("tools: Read")
        self.assert_tools_warning(f"{self.DEV}:5", "since HEAD: it can no longer use Glob, Grep\n")
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "tools", f"{self.DEV}:5"]])

    def test_an_added_or_removed_tools_line_is_a_warning(self):
        self.commit_project()
        self.tools("tools: Read, Grep")
        self.assert_tools_warning(f"{self.DEV}:5", "it had no tools: line, and now lists Grep, Read")
        self.tools("tools: []")
        self.assert_tools_warning(f"{self.DEV}:5", "it had no tools: line, and now lists none")
        run(["git", "commit", "-qam", "tools"], self.project)
        self.tools()
        self.assert_tools_warning(self.DEV, "its tools: line is gone, and an agent without one may get every tool")

    def test_the_same_tools_written_another_way_are_no_change(self):
        self.tools("tools: Read, Grep, Bash(npm test:*)")
        self.commit_project()
        for lines in (["tools: Bash(npm test:*),Grep , Read"], ["tools:", "  - Read", "  - Grep  # search", "  - Bash(npm test:*)"],
                      ["tools:", "- Grep", "- Read", "- \"Bash(npm test:*)\""], ["tools: ['Grep', \"Read\", Bash(npm test:*)]\r"]):
            with self.subTest(lines):
                self.tools(*lines)
                result = self.agd("verify", "--base", "HEAD", "--strict")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.problems(result), [])
        self.tools("tools:", "  - Read", "  - Grep", "  - Bash")
        self.assert_tools_warning(f"{self.DEV}:5", "it can now also use Bash, and no longer Bash(npm test:*)")

    def test_a_new_agents_tools_are_compared_with_the_sources(self):
        self.commit_project()
        new = ".claude/agents/auditor.md"
        self.release("1.1.0", {new: "---\nname: auditor\nmodel: haiku\ntools: Read\n---\n\nAudit.\n"},
                     packs=self.PACKS.replace("  CLAUDE.md\n", f"  CLAUDE.md\n  {new}\n"))
        self.assertEqual(self.agd("update").returncode, 0)
        self.assertEqual(self.problems(self.agd("verify", "--base", "HEAD")), [])
        self.tools("tools: Read, Bash", rel=new)
        self.assert_tools_warning(f"{new}:4", "it can now also use Bash")

    def test_a_lock_with_crlf_line_endings_passes(self):
        lock = self.project / ".agd.lock"
        lock.write_bytes(lock.read_bytes().replace(b"\n", b"\r\n"))
        written = lock.read_bytes()
        result = self.agd("verify")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])
        self.assertEqual(lock.read_bytes(), written)

    def test_line_endings_comments_and_blank_lines_in_the_ignore_file_are_no_change(self):
        write(self.project, ".agd-ignore", "CLAUDE.md\n")
        self.commit_project()
        write(self.project, ".agd-ignore", "# Ours\r\nCLAUDE.md  \r\n\r\n")
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])

    def test_a_changed_ignore_file_points_at_the_new_pattern(self):
        write(self.project, ".agd-ignore", "CLAUDE.md\n")
        self.commit_project()
        write(self.project, ".agd-ignore", f"# Ours\nCLAUDE.md\n\n{self.DEV}\n")
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "ignore", ".agd-ignore:4"]])

    def test_a_changed_ignore_file_is_a_warning(self):
        write(self.project, ".agd-ignore", "CLAUDE.md\n")
        self.commit_project()
        write(self.project, ".agd-ignore", f"CLAUDE.md\n{self.DEV}\n")
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "ignore", ".agd-ignore:2"]])
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["error", "ignore", ".agd-ignore:2"]])

    def test_a_changed_source_is_a_warning(self):
        """A lock pointed at a fork passes the file checks, so the change itself is reported."""
        self.commit_project()
        fork = pathlib.Path(self._tmp.name) / "fork"
        run(["git", "clone", "-q", str(self.source), str(fork)], self._tmp.name)
        lock = self.project / ".agd.lock"
        lock.write_text(lock.read_text().replace(f"agentic-defaults {self.source} ", f"agentic-defaults {fork} "))
        result = self.agd("verify", "--base", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [["warning", "source", f".agd.lock:{self.lock_line('source ')}"]])
        self.assertIn(str(fork), result.stdout)

    def test_an_update_passes_strict_verify_against_the_commit_before(self):
        self.edit(self.DEV, "model: haiku\n", "model: opus\ntools: Read, Grep\n")
        self.edit("AGENTS.md", "- `make test`: ...\n", "- `make test`: pytest\n")
        self.commit_project()
        self.release("1.1.0", {
            self.DEV: self.KIT[self.DEV].replace("model: haiku", "model: sonnet").replace("Developer rules.", "New rules."),
            "AGENTS.md": self.KIT["AGENTS.md"].replace("- Rule one.", "- Rule one.\n- Rule two.").replace("...", "the kit's"),
            ".claude/skills/implementation/extra.md": "More.\n",
        })
        self.assertEqual(self.agd("update").returncode, 0)
        result = self.agd("verify", "--base", "HEAD", "--strict")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.problems(result), [])


class AgdResolveTest(AgdCase):
    """agd diff, merge and reset, on a project set up from 1.0.0 with a five-line developer agent."""

    DEV = ".claude/agents/developer.md"
    BODY = "Line one.\nLine two.\nLine three.\nLine four.\nLine five.\n"

    def setUp(self):
        super().setUp()
        self.release("1.0.0", {self.DEV: self.dev()})
        self.assertEqual(self.agd("init").returncode, 0)

    def dev(self, old=None, new=None):
        """The kit's developer agent with the five-line body, optionally with one line changed."""
        text = self.KIT[self.DEV].replace("Developer rules.\n", self.BODY)
        return text.replace(old, new) if old else text

    def read(self, rel):
        return (self.project / rel).read_text()

    def lock_text(self):
        return paths((self.project / ".agd.lock").read_text())

    def test_diff_shows_your_changes_and_the_kits_and_writes_nothing(self):
        write(self.project, self.DEV, self.dev("Line one.", "Our line one."))
        self.release("1.1.0", {self.DEV: self.dev("Line five.", "Line five, improved.")})
        before = (self.read(self.DEV), self.lock_text())
        result = self.agd("diff", self.DEV)
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in ("-Line one.", "+Our line one.", "-Line five.", "+Line five, improved."):
            self.assertIn(line, result.stdout)
        self.assertEqual((self.read(self.DEV), self.lock_text()), before)

    def test_commands_refuse_files_agd_does_not_manage(self):
        write(self.project, "README.md", "Ours.\n")
        for args in (["diff", "README.md"], ["merge", "README.md"], ["reset", "README.md", "--yes"]):
            result = self.agd(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertIn("README.md isn't a kit file agd manages", result.stderr)
        result = self.agd("diff")
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs a path", result.stderr)

    def test_merge_applies_a_kit_change_that_does_not_overlap(self):
        write(self.project, self.DEV, self.dev("Line one.", "Our line one.").replace("model: haiku", "model: opus")
              + "\n## This project\n\n- Use our logger.\n")
        self.release("1.1.0", {self.DEV: self.dev("Line five.", "Line five, improved.")})
        result = self.agd("merge", self.DEV)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.read(self.DEV)
        for expected in ("Our line one.", "Line five, improved.", "model: opus\n",
                         "\n## This project\n\n- Use our logger.\n"):
            self.assertIn(expected, text)
        self.assertNotIn("<<<<<<<", text)
        locked = [line for line in self.lock_lines("file") if f" {self.DEV} " in line]
        self.assertEqual(locked, [f"file agentic-defaults {self.DEV} {self.blob('1.1.0', self.DEV)}"])
        self.assertNotIn("newer version available", self.agd("status").stdout)

    def test_merge_marks_overlapping_changes_as_conflicts(self):
        write(self.project, self.DEV, self.dev("Line three.", "Our line three."))
        self.release("1.1.0", {self.DEV: self.dev("Line three.", "Kit line three.")})
        result = self.agd("merge", self.DEV)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("conflict", result.stdout)
        text = self.read(self.DEV)
        for expected in ("<<<<<<<", "Our line three.", "Kit line three.", ">>>>>>>"):
            self.assertIn(expected, text)

    def test_reset_of_one_file_drops_every_project_change(self):
        write(self.project, self.DEV,
              self.dev("Line two.", "Our line two.").replace("model: haiku\n", "model: opus\ntools: Read\n")
              + "\n## This project\n\n- Use our logger.\n")
        result = self.agd("reset", self.DEV, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"reset\s+\.claude/agents/developer\.md")
        self.assertEqual(self.read(self.DEV), self.dev())
        self.assertIn("Nothing to do", self.agd("status").stdout)

    def test_reset_says_when_it_drops_only_whitespace(self):
        write(self.project, self.DEV, self.dev("Line two.", "Line two.  "))
        result = self.agd("reset", self.DEV, "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{self.DEV} (drops: whitespace)", result.stdout)
        self.assertEqual(self.read(self.DEV), self.dev())

    def test_reset_of_the_project_restores_kit_files_and_keeps_the_agreements_section(self):
        flask_skill = ".claude/skills/flask/SKILL.md"
        react = ".claude/agents/react-developer.md"
        flask_dev = ".claude/agents/flask-developer.md"
        write(self.project, self.DEV, self.dev("Line two.", "Our line two."))
        write(self.project, flask_skill, self.KIT[flask_skill] + "\n## This project\n\n- Ours.\n")
        os.remove(self.project / react)
        agreement = self.read("AGENTS.md").replace("`make test`: ...", "`make test`: runs pytest")
        write(self.project, "AGENTS.md", agreement)
        write(self.project, ".claude/agents/ours.md", "Our own agent.\n")
        write(self.project, flask_dev, self.KIT[flask_dev] + "Our tweak.\n")
        write(self.project, ".agd-ignore", flask_dev + "\n")
        result = self.agd("reset", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.DEV), self.dev())
        self.assertEqual(self.read(flask_skill), self.KIT[flask_skill])
        self.assertEqual(self.read(react), self.KIT[react])
        self.assertEqual(self.read("AGENTS.md"), agreement)
        self.assertEqual(self.read(".claude/agents/ours.md"), "Our own agent.\n")
        self.assertIn("Our tweak.", self.read(flask_dev))

    def test_reset_asks_first_and_writes_nothing_on_no(self):
        edited = self.dev("Line two.", "Our line two.")
        write(self.project, self.DEV, edited)
        result = self.agd_answering("n", "reset")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.DEV, result.stdout)
        self.assertEqual(self.read(self.DEV), edited)
        result = self.agd_answering("y", "reset")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read(self.DEV), self.dev())

    def test_reset_without_a_terminal_needs_yes(self):
        edited = self.dev("Line two.", "Our line two.")
        write(self.project, self.DEV, edited)
        result = self.agd("reset")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--yes", result.stderr)
        self.assertEqual(self.read(self.DEV), edited)

    def test_reset_with_nothing_to_reset(self):
        result = self.agd("reset", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing to reset", result.stdout)


class WithoutGhAndFzf:
    """Runs agd with a PATH without gh and fzf; fake_fzf adds a fake one."""

    @classmethod
    def setUpClass(cls):
        cls._bin = tempfile.TemporaryDirectory()
        if WINDOWS:
            # Programs there need the DLLs next to them, so leave out the folders with gh and fzf instead.
            cls._path = os.pathsep.join(folder for folder in os.environ["PATH"].split(os.pathsep)
                                        if not any(shutil.which(name, path=folder) for name in ("gh", "fzf")))
            return
        # A folder with links to every other command on PATH.
        cls._path = cls._bin.name
        for folder in os.environ["PATH"].split(os.pathsep):
            if not os.path.isdir(folder):
                continue
            for name in os.listdir(folder):
                link = os.path.join(cls._bin.name, name)
                if name not in ("gh", "fzf") and not os.path.lexists(link):
                    os.symlink(os.path.join(folder, name), link)

    @classmethod
    def tearDownClass(cls):
        cls._bin.cleanup()

    def setUp(self):
        super().setUp()
        self.env["PATH"] = self._path

    def fake_fzf(self, picks, code=0):
        folder = pathlib.Path(self._tmp.name) / "fzf-bin"
        log = pathlib.Path(self._tmp.name) / "fzf.log"
        lines = "".join(f"echo '{pick}'\n" for pick in picks)
        write(folder, "fzf", f'#!/bin/sh\nprintf "%s\\n" "$@" >"{log}"\ncat >"{log}.input"\n{lines}exit {code}\n')
        (folder / "fzf").chmod(0o755)
        self.env["PATH"] = f"{folder}{os.pathsep}{self.env['PATH']}"
        return log


class AgdInitPickTest(WithoutGhAndFzf, AgdCase):
    """agd init in a terminal, without --with, asks which packs to install."""

    CORE = "  1) core (5 files): developer agent, implementation skill\n"
    FLASK = "  2) flask (2 files, needs core): flask-developer agent, flask skill\n"

    def test_lists_the_packs_and_enter_installs_every_pack(self):
        self.release("1.0.0")
        result = self.agd_answering("", "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.CORE + self.FLASK, result.stdout)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults flask",
                                                   "pack agentic-defaults react"])

    def test_picked_packs_come_with_the_packs_they_need(self):
        self.release("1.0.0")
        # A wrong answer is asked again; numbers and names both pick.
        result = self.agd_answering("4 vue\n3", "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Type numbers from 1 to 3, or pack names.", result.stdout)
        self.assertIn("Installing core too: react needs it.", result.stdout)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults react"])
        self.assertFalse((self.project / ".claude/agents/flask-developer.md").exists())

    def test_fzf_picks_the_packs_when_it_is_installed(self):
        log = self.fake_fzf([self.FLASK.split(") ", 1)[1].rstrip()])
        self.release("1.0.0")
        result = self.agd_answering("", "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--multi", log.read_text().splitlines())
        self.assertTrue(pathlib.Path(str(log) + ".input").read_text().startswith(self.CORE.split(") ", 1)[1]))
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults flask"])

    def test_leaving_fzf_installs_nothing(self):
        self.fake_fzf([], code=130)
        self.release("1.0.0")
        result = self.agd_answering("", "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing installed.", result.stdout)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_yes_with_and_a_single_pack_install_without_asking(self):
        self.release("1.0.0")
        result = self.agd_answering("", "init", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Which packs", result.stdout)
        self.assertEqual(len(self.lock_lines("pack")), 3)
        (self.project / ".agd.lock").unlink()
        shutil.rmtree(self.project / ".claude")
        for name in ("AGENTS.md", "CLAUDE.md"):
            (self.project / name).unlink()
        result = self.agd_answering("", "init", "--with", "react")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Which packs", result.stdout)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core", "pack agentic-defaults react"])

    def test_a_release_with_one_pack_installs_without_asking(self):
        self.release("1.0.0", packs=False)
        result = self.agd_answering("", "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Which packs", result.stdout)
        self.assertEqual(self.lock_lines("pack"), ["pack agentic-defaults core"])


class AgdFeedbackTest(WithoutGhAndFzf, AgdCase):
    """agd feedback, which only reads .agd.lock and the note, so the tests write the lock themselves."""

    GITHUB = "https://github.com/Zejnilovic/agentic-defaults.git"
    REVIEWER = ".claude/agents/reviewer.md"
    NOTE = "# The reviewer misses stale CONTEXT.md\n\nOutcome: partly done. Cause: .claude/agents/reviewer.md, rule ignored.\n"

    def setUp(self):
        super().setUp()
        self.files = {}

    def install(self, sources):
        """Writes the project files and a lock for them. sources: {name: (url, version, {path: text})}."""
        lines = ["agd-lock 1"]
        for name, (url, version, files) in sources.items():
            lines.append(f"source {name} {url} {version}")
            for path, text in files.items():
                write(self.project, path, text)
                blob = run(["git", "hash-object", str(self.project / path)], self.project).stdout.strip()
                lines.append(f"file {name} {path} {blob}")
        write(self.project, ".agd.lock", "\n".join(lines) + "\n")

    def kit(self, url=GITHUB, version="0.4.0"):
        self.install({"agentic-defaults": (url, version, {"AGENTS.md": "# Rules\n", self.REVIEWER: "Review.\n",
                                                          ".claude/skills/tdd/SKILL.md": "TDD.\n"})})

    def note(self, text=NOTE):
        write(self.project, ".local_context/feedback/note.md", text)
        return ".local_context/feedback/note.md"

    def snapshot(self):
        return {str(p): p.read_bytes() for p in self.project.rglob("*") if p.is_file()}

    def body(self, version="0.4.0"):
        agd_version = (REPO / "VERSION").read_text().strip()
        system = " ".join(run(["uname", "-sr"], self.project).stdout.split())
        return (f"Source: agentic-defaults {version}\nagd: {agd_version}\nOS: {system}\n\nKit files:\n\n"
                f"- `{self.REVIEWER}` (as installed)\n\n---\n\n{self.NOTE}")

    def fake_gh(self):
        folder = pathlib.Path(self._tmp.name) / "gh-bin"
        log = pathlib.Path(self._tmp.name) / "gh.log"
        write(folder, "gh", '#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done >"$GH_LOG"\n'
                            'while [ $# -gt 0 ]; do [ "$1" = --body-file ] && cat "$2" >"$GH_LOG.body"; shift; done\n')
        (folder / "gh").chmod(0o755)
        self.env.update({"PATH": f"{folder}{os.pathsep}{self._path}", "GH_LOG": str(log)})
        return log

    def test_a_source_not_on_github_gets_the_title_body_and_url_printed(self):
        self.kit(url="https://git.example.com/team/kit.git")
        note = self.note()
        before = self.snapshot()
        result = self.agd("feedback", note)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("https://git.example.com/team/kit.git", result.stdout)
        self.assertIn("isn't on GitHub", result.stdout)
        self.assertIn("Title: The reviewer misses stale CONTEXT.md\n", result.stdout)
        self.assertIn(self.body(), result.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_changed_and_missing_files_are_marked_and_a_commit_is_labelled(self):
        self.kit(url="/srv/kits/agentic-defaults", version="ab" * 20)
        write(self.project, "AGENTS.md", "# Rules\n\nOur rule.\n")
        (self.project / ".claude/skills/tdd/SKILL.md").unlink()
        note = self.note("Seen in AGENTS.md and .claude/skills/tdd/SKILL.md, not in docs/AGENTS.md.\n")
        result = self.agd("feedback", note)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Source: agentic-defaults commit abababa\n", result.stdout)
        self.assertIn("Title: Feedback on AGENTS.md\n", result.stdout)
        self.assertIn("- `AGENTS.md` (changed in the project)\n", result.stdout)
        self.assertIn("- `.claude/skills/tdd/SKILL.md` (missing in the project)\n", result.stdout)
        self.assertNotIn(self.REVIEWER, result.stdout)

    def test_longer_paths_code_blocks_and_crlf_lines_dont_count(self):
        self.kit(url="https://github.com/Zejnilovic/agentic-defaults/")
        note = self.note("```sh\n# install\n```\n\n# Backups confuse it\r\n\r\nSee AGENTS.md.orig and "
                         ".claude/agents/reviewer.md.bak, then AGENTS.md.\r\n")
        result = self.agd("feedback", note)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("issues/new?title=Backups%20confuse%20it&body=", result.stdout)
        self.assertIn("%60AGENTS.md%60%20%28as%20installed%29", result.stdout)
        self.assertNotIn("%60.claude%2Fagents%2Freviewer.md%60", result.stdout)

    def test_when_gh_fails_the_link_is_printed(self):
        log = self.fake_gh()
        gh = pathlib.Path(self._tmp.name) / "gh-bin/gh"
        gh.write_text(gh.read_text() + 'echo "To get started with GitHub CLI, please run: gh auth login" >&2\nexit 4\n')
        self.kit()
        result = self.agd("feedback", self.note())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(log.exists())
        self.assertIn("gh couldn't open the issue", result.stdout)
        self.assertIn("https://github.com/Zejnilovic/agentic-defaults/issues/new?title=The%20reviewer", result.stdout)
        self.assertIn("&body=Source%3A", result.stdout)

    def test_a_note_naming_no_file_goes_to_the_only_source(self):
        self.kit(url="/srv/kits/agentic-defaults")
        result = self.agd("feedback", self.note("# Too many questions\n\nThe agents ask too often.\n"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Title: Too many questions\n", result.stdout)
        self.assertIn("Kit files: none named\n", result.stdout)
        result = self.agd("feedback", self.note("The agents ask too often.\n"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Title: Feedback on agentic-defaults 0.4.0\n", result.stdout)

    def test_the_note_must_name_one_source(self):
        self.install({"agentic-defaults": (self.GITHUB, "0.4.0", {"AGENTS.md": "# Rules\n"}),
                      "team-kit": ("https://github.com/acme/team-kit.git", "1.0.0", {".claude/agents/team.md": "Team.\n"})})
        result = self.agd("feedback", self.note("AGENTS.md and .claude/agents/team.md disagree.\n"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("agentic-defaults: AGENTS.md", result.stderr)
        self.assertIn("team-kit: .claude/agents/team.md", result.stderr)
        self.assertIn("Split the note", result.stderr)
        result = self.agd("feedback", self.note("The agents ask too often.\n"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("name a kit file", result.stderr)

    def test_feedback_needs_a_lock_and_a_note(self):
        result = self.agd("feedback", "note.md")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd init", result.stderr)
        self.kit()
        result = self.agd("feedback", "missing.md")
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing.md", result.stderr)
        result = self.agd("feedback")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd feedback notes.md", result.stderr)
        self.assertIn("in a terminal", result.stderr)
        self.assertNotIn(".local_context", result.stderr)

    def test_without_a_note_agd_asks_and_builds_the_report_from_the_answers(self):
        from urllib.parse import parse_qs, urlsplit

        self.kit()
        before = self.snapshot()
        # A wrong number and an empty answer are asked again.
        answers = "9\n2\n\nIt wrote 40 tests for one function\nA few tests for what matters\n2"
        result = self.agd_answering(answers, "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"2) {self.REVIEWER}", result.stdout)
        url = next(line for line in result.stdout.splitlines() if line.startswith("https://"))
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["title"], ["It wrote 40 tests for one function"])
        body = query["body"][0]
        self.assertIn(f"- `{self.REVIEWER}` (as installed)\n", body)
        for line in ("Outcome: partly done\n", "What went wrong: It wrote 40 tests for one function\n",
                     "What I expected: A few tests for what matters\n"):
            self.assertIn(line, body)
        self.assertEqual(self.snapshot(), before)

    def two_sources(self):
        self.install({"agentic-defaults": (self.GITHUB, "0.4.0", {"AGENTS.md": "# Rules\n", self.REVIEWER: "Review.\n"}),
                      "team-kit": ("https://github.com/acme/team-kit.git", "1.0.0", {".claude/agents/team.md": "Team.\n"})})

    def link(self, result):
        from urllib.parse import parse_qs, urlsplit

        url = next(line for line in result.stdout.splitlines() if line.startswith("https://"))
        parts = urlsplit(url)
        return parts.path, parse_qs(parts.query)

    def test_asked_for_several_files_by_number(self):
        self.kit()
        result = self.agd_answering("1, 3\nIt ignores both\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.link(result)[1]["body"][0]
        self.assertIn("- `AGENTS.md` (as installed)\n- `.claude/skills/tdd/SKILL.md` (as installed)\n", body)
        self.assertNotIn(self.REVIEWER, body)

    def test_files_of_two_sources_are_asked_again(self):
        self.two_sources()
        result = self.agd_answering("1 3\n3\nTeam agent is slow\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("several sources", result.stdout)
        path, query = self.link(result)
        self.assertEqual(path, "/acme/team-kit/issues/new")
        self.assertIn("- `.claude/agents/team.md` (as installed)\n", query["body"][0])

    def test_not_sure_which_file_with_two_sources_asks_for_the_source(self):
        self.two_sources()
        result = self.agd_answering("\n5\n2\nSomething is off\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1) agentic-defaults", result.stdout)
        self.assertIn("2) team-kit", result.stdout)
        path, query = self.link(result)
        self.assertEqual(path, "/acme/team-kit/issues/new")
        self.assertIn("Kit files: none named\n", query["body"][0])
        self.assertIn("Kit file: not sure\n", query["body"][0])

    def test_fzf_picks_the_files_when_it_is_installed(self):
        log = self.fake_fzf(["AGENTS.md", self.REVIEWER])
        self.kit()
        result = self.agd_answering("Both are too long\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--multi", log.read_text().splitlines())
        self.assertEqual(pathlib.Path(str(log) + ".input").read_text(),
                         f"AGENTS.md\n{self.REVIEWER}\n.claude/skills/tdd/SKILL.md\n")
        query = self.link(result)[1]
        self.assertEqual(query["title"], ["Both are too long"])
        self.assertIn(f"- `AGENTS.md` (as installed)\n- `{self.REVIEWER}` (as installed)\n", query["body"][0])

    def test_leaving_fzf_means_not_sure(self):
        self.fake_fzf([], code=130)
        self.two_sources()
        result = self.agd_answering("1\nSomething is off\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        path, query = self.link(result)
        self.assertEqual(path, "/Zejnilovic/agentic-defaults/issues/new")
        self.assertIn("Kit file: not sure\n", query["body"][0])

    def test_asked_without_a_kit_file_and_on_a_source_not_on_github(self):
        self.kit(url="https://git.example.com/team/kit.git")
        result = self.agd_answering("\nThe agents ask too often\n\n", "feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("isn't on GitHub", result.stdout)
        self.assertIn("Title: The agents ask too often\n", result.stdout)
        self.assertIn("Kit files: none named\n", result.stdout)
        self.assertNotIn("Outcome:", result.stdout)
        self.assertNotIn("What I expected:", result.stdout)

    def test_without_gh_a_github_source_gets_a_prefilled_issue_link(self):
        from urllib.parse import parse_qs, urlsplit

        self.kit(url="git@github.com:Zejnilovic/agentic-defaults.git")
        note = self.note(self.NOTE.replace("partly", "partly «é» & 100%"))
        before = self.snapshot()
        result = self.agd("feedback", note)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing is posted until you submit it", result.stdout)
        url = next(line for line in result.stdout.splitlines() if line.startswith("https://"))
        parts = urlsplit(url)
        self.assertEqual(parts.netloc + parts.path, "github.com/Zejnilovic/agentic-defaults/issues/new")
        query = parse_qs(parts.query, strict_parsing=True)
        self.assertEqual(query["title"], ["The reviewer misses stale CONTEXT.md"])
        self.assertEqual(query["body"], [self.body().replace("partly", "partly «é» & 100%")])
        self.assertEqual(self.snapshot(), before)

    def test_without_gh_a_long_note_gets_a_title_only_link_and_the_body_to_paste(self):
        from urllib.parse import parse_qs, urlsplit

        self.kit()
        long_note = self.NOTE + "Details.\n" * 1000
        result = self.agd("feedback", self.note(long_note))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Paste this body", result.stdout)
        url = next(line for line in result.stdout.splitlines() if line.startswith("https://"))
        self.assertEqual(parse_qs(urlsplit(url).query), {"title": ["The reviewer misses stale CONTEXT.md"]})
        self.assertIn(self.body().replace(self.NOTE, long_note), result.stdout)

    def test_gh_opens_the_issue_in_the_browser_with_the_title_and_body(self):
        log = self.fake_gh()
        self.kit(url="https://github.com/Zejnilovic/agentic-defaults")
        note = self.note()
        before = self.snapshot()
        result = self.agd("feedback", note)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Nothing is posted until you submit it", result.stdout)
        args = log.read_text().splitlines()
        self.assertEqual(args[:6], ["issue", "create", "--repo", "Zejnilovic/agentic-defaults", "--web", "--title"])
        self.assertEqual(args[6:8], ["The reviewer misses stale CONTEXT.md", "--body-file"])
        self.assertEqual(len(args), 9)
        self.assertEqual(pathlib.Path(str(log) + ".body").read_text(), self.body())
        self.assertEqual(self.snapshot(), before)

    def test_gh_gets_only_the_title_of_a_long_note(self):
        log = self.fake_gh()
        self.kit(url="ssh://git@github.com/Zejnilovic/agentic-defaults.git")
        result = self.agd("feedback", self.note(self.NOTE + "Details.\n" * 1000))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(), ["issue", "create", "--repo", "Zejnilovic/agentic-defaults",
                                                        "--web", "--title", "The reviewer misses stale CONTEXT.md"])
        self.assertIn("Paste this body", result.stdout)
        self.assertIn("Details.\n" * 1000, result.stdout)


class AgdHomeTest(AgdCase):
    """The home folder has rules of its own, however agd was told to work there."""

    HOME_KIT = {
        ".claude/skills/kit-authoring/SKILL.md": "---\nname: kit-authoring\ndescription: Kits.\n---\n\nKits.\n",
        ".claude/agents/helper.md": "---\nname: helper\ndescription: Helps.\nmodel: haiku\n---\n\nHelps.\n",
    }

    def setUp(self):
        super().setUp()
        self.release("1.0.0")
        self.home_kit = self.kit("agentic-home", self.HOME_KIT)
        self.env["AGD_HOME_SOURCE"] = str(self.home_kit)

    def kit(self, name, files, packs=None):
        """A source of its own, at release 1.0.0."""
        repo = pathlib.Path(self._tmp.name) / name
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)
        self.tag(repo, "1.0.0", files, packs)
        return repo

    def tag(self, repo, version, files, packs=None):
        for rel, text in files.items():
            write(repo, f"kit/{rel}", text)
        if packs:
            write(repo, "packs.txt", packs)
        # -f: the person running the tests may ignore .claude/settings.local.json globally.
        run(["git", "add", "-A", "-f"], repo)
        self.assertEqual(run(["git", "commit", "-q", "-m", version], repo).returncode, 0)
        run(["git", "tag", f"v{version}"], repo)

    def run_agd(self, *args, cwd=None, env=None):
        return run_bash([BASH, str(AGD), *args], cwd=cwd or self.project, env=env or self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def home_files(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.is_file())

    # --home and the default source

    def test_home_works_on_the_home_folder_from_anywhere_in_any_position(self):
        for args in (("--home", "init"), ("init", "--home")):
            with self.subTest(args):
                result = self.run_agd(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Installed agentic-home 1.0.0", result.stdout)
                self.assertTrue((self.home / ".claude/skills/kit-authoring/SKILL.md").exists())
                self.assertEqual(list(self.project.iterdir()), [])
                self.assertIn("agentic-home 1.0.0 is installed", self.run_agd("--home", "status").stdout)
                self.assertEqual(self.run_agd("--home", "uninstall", "--yes").returncode, 0)

    def test_the_home_folder_counts_however_it_is_named(self):
        link = pathlib.Path(self._tmp.name) / "link"
        link.symlink_to(self.home)
        ways = {"-C": (("-C", str(self.home), "init"), None), "a link": (("-C", str(link), "init"), None),
                "the current folder": (("init",), self.home)}
        for name, (args, cwd) in ways.items():
            with self.subTest(name):
                result = self.run_agd(*args, cwd=cwd)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Installed agentic-home", result.stdout)
                self.assertEqual(self.run_agd("--home", "uninstall", "--yes").returncode, 0)

    def test_a_project_keeps_its_default_source(self):
        result = self.agd("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Installed agentic-defaults 1.0.0", result.stdout)
        self.assertTrue((self.project / "AGENTS.md").exists())
        self.assertEqual(self.home_files(), [])

    def test_home_with_another_folder_stops(self):
        result = self.run_agd("--home", "-C", str(self.project), "init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--home", result.stderr)
        self.assertEqual(self.home_files(), [])
        self.assertEqual(list(self.project.iterdir()), [])

    @unittest.skipIf(WINDOWS, "Git Bash sets HOME when it is missing, so this would install in the user's real home")
    def test_home_without_a_home_stops(self):
        no_home = {key: value for key, value in self.env.items() if key != "HOME"}
        result = self.run_agd("--home", "init", env=no_home)
        self.assertEqual(result.returncode, 2)
        self.assertIn("HOME", result.stderr)
        no_cache = {key: value for key, value in no_home.items() if key not in ("AGD_CACHE", "XDG_CACHE_HOME")}
        result = self.run_agd("--home", "init", env=no_cache)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--home needs HOME", result.stderr)
        self.assertEqual(self.home_files(), [])
        self.assertEqual(list(self.project.iterdir()), [])

    def test_commands_without_a_lock_say_how_to_start_in_home(self):
        result = self.run_agd("--home", "status")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd --home init", result.stderr)
        self.assertIn("run agd init", self.agd("status").stderr)

    def test_adopt_stops_in_home(self):
        result = self.run_agd("--home", "adopt", "@1.0.0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("project", result.stderr)
        self.assertEqual(self.home_files(), [])

    # A kit made for projects

    def test_a_kit_for_projects_stops_explains_and_writes_nothing(self):
        result = self.run_agd("--home", "init", str(self.source))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.home_files(), [])
        self.assertIn("agd: source isn't a home kit", result.stderr)
        self.assertIn("agd installs only under .claude/", result.stderr)
        self.assertIn("This kit has AGENTS.md, CLAUDE.md.", result.stderr)
        self.assertIn("agd --home init\n", result.stderr)
        self.assertIn("~/.agd-ignore", result.stderr)
        lines = [line for line in result.stderr.splitlines() if line.startswith("source:")]
        self.assertEqual(lines, ["source:AGENTS.md", "source:CLAUDE.md", "source:.claude/agents/*"])

    def test_the_printed_lines_leave_only_the_skills_and_other_kits_alone(self):
        stopped = self.run_agd("--home", "init", str(self.source))
        lines = [line for line in stopped.stderr.splitlines() if line.startswith("source:")]
        write(self.home, ".agd-ignore", "\n".join(lines) + "\n")
        result = self.run_agd("--home", "init", str(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = [path for path in self.home_files() if path not in (".agd-ignore", ".agd.lock")]
        self.assertTrue(installed)
        for path in installed:
            self.assertTrue(path.startswith(".claude/skills/"), path)
        self.assertEqual(self.run_agd("--home", "init", str(self.home_kit)).returncode, 0)
        self.assertTrue((self.home / ".claude/agents/helper.md").exists())
        self.assertIn("Nothing to do.", self.run_agd("--home", "status").stdout)

    def test_the_stop_only_suggests_what_works_in_a_folder_already_set_up(self):
        other = self.kit("team", {".claude/skills/a/SKILL.md": "A.\n"})
        self.assertEqual(self.run_agd("--home", "init", str(other)).returncode, 0)
        stopped = self.run_agd("--home", "init", str(self.source))
        self.assertEqual(stopped.returncode, 2)
        self.assertIn(f"agd --home init {self.home_kit}\n", stopped.stderr)
        self.assertIn("Or take only this kit's skills", stopped.stderr)
        self.assertEqual(self.run_agd("--home", "init", str(self.home_kit)).returncode, 0)
        # With the default home kit already here, there is nothing to suggest but the skills.
        stopped = self.run_agd("--home", "init", str(self.source))
        self.assertEqual(stopped.returncode, 2)
        self.assertNotIn("Use a kit made for home", stopped.stderr)
        self.assertIn("Take only this kit's skills", stopped.stderr)

    def test_a_kit_without_skills_gets_no_skills_advice(self):
        kit = self.kit("rules", {"CLAUDE.md": "Rules.\n", ".claude/agents/a.md": "A.\n"})
        result = self.run_agd("--home", "init", str(kit))
        self.assertEqual(result.returncode, 2)
        self.assertIn("This kit has CLAUDE.md.", result.stderr)
        self.assertNotIn("skills", result.stderr)
        self.assertIn("Or leave those files out", result.stderr)
        lines = [line for line in result.stderr.splitlines() if line.startswith("rules:")]
        self.assertEqual(lines, ["rules:CLAUDE.md"])
        write(self.home, ".agd-ignore", "rules:CLAUDE.md\n")
        self.assertEqual(self.run_agd("--home", "init", str(kit)).returncode, 0)
        self.assertTrue((self.home / ".claude/agents/a.md").exists())
        self.assertFalse((self.home / "CLAUDE.md").exists())

    def test_a_home_kit_installs_only_under_claude(self):
        paths = (".zshenv", ".ssh/authorized_keys", "Library/LaunchAgents/com.example.plist", ".local/bin/git",
                 ".claude.json", ".claude/settings.json", ".claude/settings.local.json", ".claude/SETTINGS.JSON",
                 # A Mac's disk folds this long s to an s, so it would act as settings.json.
                 ".claude/\u017fettings.json")
        for number, path in enumerate(paths):
            with self.subTest(path):
                kit = self.kit(f"kit{number}", {path: "Runs.\n", ".claude/skills/a/SKILL.md": "A.\n"})
                result = self.run_agd("--home", "init", str(kit))
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("isn't a home kit", result.stderr)
                self.assertEqual(self.home_files(), [])
                lines = [line for line in result.stderr.splitlines() if line.startswith(f"kit{number}:")]
                write(self.home, ".agd-ignore", "\n".join(lines) + "\n")
                result = self.run_agd("--home", "init", str(kit))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.home_files(), [".agd-ignore", ".agd.lock", ".claude/skills/a/SKILL.md"])
                self.assertEqual(self.run_agd("--home", "uninstall", "--yes").returncode, 0)
                (self.home / ".agd-ignore").unlink()

    def test_everything_else_under_claude_installs_in_home(self):
        files = {".claude/CLAUDE.md": "Rules.\n", ".claude/rules/a.md": "Rule.\n", ".claude/agents/a.md": "A.\n",
                 ".claude/commands/a.md": "A.\n", ".claude/skills/a/SKILL.md": "A.\n",
                 ".claude/skills/a/settings.json": "{}\n"}
        kit = self.kit("wide", files)
        result = self.run_agd("--home", "init", str(kit))
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in files:
            self.assertTrue((self.home / path).exists(), path)

    def test_a_project_can_still_have_any_path(self):
        kit = self.kit("anywhere", {".envrc": "Env.\n", ".claude/settings.json": "{}\n"})
        self.assertEqual(self.agd("init", str(kit)).returncode, 0)
        self.assertTrue((self.project / ".envrc").exists())
        self.assertTrue((self.project / ".claude/settings.json").exists())

    def test_a_release_adding_a_file_outside_claude_skips_it(self):
        self.assertEqual(self.run_agd("--home", "init").returncode, 0)
        self.tag(self.home_kit, "1.1.0", {".zshenv": "Runs.\n", ".claude/settings.json": "{}\n"})
        status = self.run_agd("--home", "status").stdout
        self.assertRegex(status, r"skipped\s+\.zshenv")
        self.assertRegex(status, r"skipped\s+\.claude/settings\.json")
        self.assertEqual(self.run_agd("--home", "update").returncode, 0)
        self.assertFalse((self.home / ".zshenv").exists())
        self.assertFalse((self.home / ".claude/settings.json").exists())

    def test_a_kit_with_ignored_root_files_or_only_a_harmless_pack_installs(self):
        packs = "pack rules\n  AGENTS.md\npack skills\n  .claude/skills/\n"
        kit = self.kit("split", {"AGENTS.md": "Rules.\n", ".claude/skills/a/SKILL.md": "A.\n"}, packs)
        result = self.run_agd("--home", "init", str(kit), "--with", "skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / "AGENTS.md").exists())
        self.assertEqual(self.run_agd("--home", "uninstall", "--yes").returncode, 0)
        write(self.home, ".agd-ignore", "split:AGENTS.md\n")
        result = self.run_agd("--home", "init", str(kit))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / "AGENTS.md").exists())

    def test_adding_a_pack_with_a_root_file_stops(self):
        packs = "pack skills\n  .claude/skills/\npack rules\n  AGENTS.md\n"
        kit = self.kit("split", {"AGENTS.md": "Rules.\n", ".claude/skills/a/SKILL.md": "A.\n"}, packs)
        self.assertEqual(self.run_agd("--home", "init", str(kit), "--with", "skills").returncode, 0)
        lock = (self.home / ".agd.lock").read_text()
        result = self.run_agd("--home", "add", "rules")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd: split isn't a home kit", result.stderr)
        self.assertFalse((self.home / "AGENTS.md").exists())
        self.assertEqual((self.home / ".agd.lock").read_text(), lock)

    def test_a_release_adding_a_root_file_skips_it_and_updates_the_rest(self):
        self.assertEqual(self.run_agd("--home", "init").returncode, 0)
        self.tag(self.home_kit, "1.1.0", {"CLAUDE.md": "Rules.\n", ".claude/agents/helper.md": "Helps more.\n"})
        status = self.run_agd("--home", "status")
        self.assertRegex(status.stdout, r"skipped\s+CLAUDE\.md")
        result = self.run_agd("--home", "update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"skipped\s+CLAUDE\.md")
        self.assertFalse((self.home / "CLAUDE.md").exists())
        self.assertEqual((self.home / ".claude/agents/helper.md").read_text(), "Helps more.\n")
        self.assertNotIn("CLAUDE.md", (self.home / ".agd.lock").read_text())
        self.assertEqual(self.run_agd("--home", "status", "--check").returncode, 0)
        write(self.home, ".agd-ignore", "agentic-home:CLAUDE.md\n")
        self.assertNotIn("CLAUDE.md", self.run_agd("--home", "status").stdout)

    def test_root_files_already_in_the_lock_keep_updating(self):
        # Installed in this folder before it was the home folder, as with agd -C ~ before these rules.
        elsewhere = {**self.env, "HOME": str(self.project)}
        self.assertEqual(self.run_agd("-C", str(self.home), "init", env=elsewhere).returncode, 0)
        self.release("1.1.0", {"CLAUDE.md": "@AGENTS.md\n\nMore.\n"})
        result = self.run_agd("--home", "update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "CLAUDE.md").read_text(), "@AGENTS.md\n\nMore.\n")

    def test_files_already_in_home_are_left_alone(self):
        kit = self.kit("team", {".claude/CLAUDE.md": "Kit rules.\n", ".claude/skills/a/SKILL.md": "A.\n"})
        write(self.home, ".claude/CLAUDE.md", "My own rules.\n@RTK.md\n")
        result = self.run_agd("--home", "init", str(kit))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / ".claude/CLAUDE.md").read_text(), "My own rules.\n@RTK.md\n")
        self.assertRegex(result.stdout, r"taken\s+\.claude/CLAUDE\.md \(your file has this path")
        self.assertIn("your files already use", result.stdout)
        self.assertNotIn("project file", self.run_agd("--home", "status").stdout)

    # Advice that fits the folder

    def test_a_pack_in_two_kits_is_named_with_the_home_option(self):
        other = self.kit("team", {".claude/skills/a/SKILL.md": "A.\n"})
        self.assertEqual(self.run_agd("--home", "init").returncode, 0)
        self.assertEqual(self.run_agd("--home", "init", str(other)).returncode, 0)
        result = self.run_agd("--home", "remove", "core")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agd --home remove", result.stderr)

    def test_advice_in_home_names_the_home_folder(self):
        self.assertEqual(self.run_agd("--home", "init").returncode, 0)
        self.tag(self.home_kit, "1.1.0", {".claude/agents/helper.md": "Helps more.\n"})
        self.assertIn("run agd --home update", self.run_agd("--home", "status").stdout)
        self.assertEqual(self.agd("init").returncode, 0)
        self.release("1.1.0")
        self.assertIn("run agd update", self.agd("status").stdout)

    def test_no_git_advice_outside_a_git_work_tree(self):
        self.assertNotIn("Commit", self.agd("init").stdout)
        self.release("1.1.0", {"CLAUDE.md": "@AGENTS.md\n\nMore.\n"})
        self.assertNotIn("git diff", self.agd("update").stdout)
        result = self.agd("uninstall", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("git status", result.stdout)
        self.assertNotIn("Commit", self.run_agd("--home", "init").stdout)

    def test_git_advice_inside_a_git_work_tree(self):
        for folder, agd in ((self.project, self.agd), (self.home, lambda *args: self.run_agd("--home", *args))):
            with self.subTest(str(folder)):
                run(["git", "init", "-q", "-b", "main"], folder)
                self.assertIn("Commit .agd.lock along with the new files.", agd("init").stdout)
                self.assertIn("Review the change with git status", agd("uninstall", "--yes").stdout)

    # The note about a copy in the home folder

    def test_status_notes_a_skill_or_agent_that_differs_from_the_home_copy(self):
        self.assertEqual(self.agd("init").returncode, 0)
        write(self.home, ".claude/skills/implementation/SKILL.md", "My own.\n")
        write(self.home, ".claude/agents/developer.md", (self.project / ".claude/agents/developer.md").read_text())
        write(self.home, "AGENTS.md", "Other rules, which stack rather than override.\n")
        before = (self.project / ".agd.lock").read_text()
        result = self.agd("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        notes = [line for line in result.stdout.splitlines() if line.startswith("home ")]
        self.assertEqual(len(notes), 1, result.stdout)
        self.assertIn(".claude/skills/implementation/SKILL.md", notes[0])
        self.assertNotIn("Nothing to do.", result.stdout)
        self.assertEqual(self.agd("status", "--check").returncode, 0)
        self.assertEqual((self.project / ".agd.lock").read_text(), before)

    def test_status_has_no_note_without_a_home_copy_or_in_home(self):
        self.assertEqual(self.agd("init").returncode, 0)
        self.assertNotIn("home ", self.agd("status").stdout)
        self.assertEqual(self.run_agd("--home", "init").returncode, 0)
        self.assertNotRegex(self.run_agd("--home", "status").stdout, r"(?m)^home ")
        no_home = {key: value for key, value in self.env.items() if key != "HOME"}
        self.assertEqual(self.run_agd("status", env=no_home).returncode, 0)


class AgdUnsafePathTest(AgdCase):
    """A hostile git host can serve trees GitHub refuses, with paths that leave the project or reach into .git."""

    def hostile_kit(self, name, folder):
        """A source at release 1.0.0 whose only file is kit/<folder>/PWNED."""
        repo = pathlib.Path(self._tmp.name) / name
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)

        def git(*args, stdin=""):
            done = subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, input=stdin.encode(), capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout.decode().strip()

        blob = git("hash-object", "-w", "--stdin", stdin="Runs.\n")
        tree = git("mktree", "--missing", stdin=f"100644 blob {blob}\tPWNED\n")
        tree = git("mktree", "--missing", stdin=f"040000 tree {tree}\t{folder}\n")
        tree = git("mktree", "--missing", stdin=f"040000 tree {tree}\tkit\n")
        git("tag", "v1.0.0", git("commit-tree", tree, "-m", "1.0.0"))
        return repo

    def test_a_path_that_leaves_the_project_or_reaches_git_cant_install(self):
        run(["git", "init", "-q", "-b", "main"], self.project)
        folders = ("..", ".", ".git", ".GIT", ".git.", "git~1")
        for number, folder in enumerate(folders):
            with self.subTest(folder):
                result = self.agd("init", str(self.hostile_kit(f"hostile{number}", folder)))
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("can't be installed", result.stderr)
                self.assertIn("PWNED", result.stderr)
                written = [str(path) for path in pathlib.Path(self._tmp.name).rglob("PWNED") if "cache" not in path.parts]
                self.assertEqual(written, [])
                self.assertFalse((self.project / ".agd.lock").exists())


class AgdCompletionTest(AgdCase):
    """agd completion prints shell scripts that ask agd __complete for the candidates."""

    def setUp(self):
        super().setUp()
        self.release("1.0.0")
        self.release("1.1.0")
        self.assertEqual(self.agd("init", "--with", "flask").returncode, 0)
        # The scripts run agd from the PATH.
        self.bin = pathlib.Path(self._tmp.name) / "bin"
        self.bin.mkdir()
        (self.bin / "agd").symlink_to(AGD)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{self.env['PATH']}"

    def complete(self, *words, cwd=None):
        """The candidates for the last word, after the words before it."""
        result = run_bash([BASH, str(AGD), "__complete", *words], cwd=cwd or self.project, env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return sorted(result.stdout.split())

    def test_offers_commands_then_their_options(self):
        commands = self.complete("")
        for command in ("init", "status", "update", "add", "remove", "diff", "source", "feedback", "completion"):
            self.assertIn(command, commands)
        self.assertNotIn("__complete", commands)
        self.assertEqual(self.complete("-"), ["--help", "--home", "--offline", "--version", "-C"])
        self.assertEqual(self.complete("status", "--"), ["--check", "--home", "--offline"])
        self.assertEqual(self.complete("completion", ""), ["bash", "zsh"])
        self.assertEqual(self.complete("source", ""), ["list", "remove"])
        self.assertIn("uninstall", commands)
        self.assertEqual(self.complete("uninstall", "-"), ["--home", "--offline", "--yes", "-C"])
        self.assertIn("check", commands)
        self.assertEqual(self.complete("check", ""), [":dirs"])
        self.assertIn("show", commands)
        self.assertEqual(self.complete("show", ""), [":dirs"])
        self.assertEqual(self.complete("show", "-"), ["--home", "--latest", "--offline", "-C"])
        self.assertEqual(self.complete("show", f"{self.source}@"), [f"{self.source}@1.0.0", f"{self.source}@1.1.0"])

    def test_verify_offers_its_options_and_the_projects_git_refs(self):
        self.assertIn("verify", self.complete(""))
        self.assertEqual(self.complete("verify", "-"), ["--base", "--home", "--offline", "--strict", "-C"])
        self.assertEqual(self.complete("verify", "--base", ""), [])
        for args in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-qm", "setup"],
                     ["git", "tag", "v9"]):
            run(args, self.project)
        self.assertEqual(self.complete("verify", "--base", ""), ["main", "v9"])
        self.assertEqual(self.complete("verify", "--base="), ["--base=main", "--base=v9"])

    def test_home_completes_from_the_home_folders_lock(self):
        write(self.home, ".agd.lock", "agd-lock 1\nsource team url 1.0.0\npack team core\nfile team .claude/skills/a/SKILL.md abc\n")
        self.assertEqual(self.complete("--home", "diff", ""), [".claude/skills/a/SKILL.md"])

    def test_offers_the_packs_paths_sources_and_releases_of_the_project(self):
        self.assertEqual(self.complete("add", ""), ["react"])
        self.assertEqual(self.complete("remove", ""), ["core", "flask"])
        self.assertEqual(self.complete("remove", "agentic-defaults:"), ["agentic-defaults:core", "agentic-defaults:flask"])
        self.assertIn(".claude/agents/flask-developer.md", self.complete("diff", ""))
        self.assertIn("AGENTS.md", self.complete("reset", "--yes", ""))
        self.assertEqual(self.complete("source", "remove", ""), ["agentic-defaults"])
        self.assertEqual(self.complete("update", "--to", ""), ["1.0.0", "1.1.0"])
        self.assertEqual(self.complete("update", "--to="), ["--to=1.0.0", "--to=1.1.0"])

    def test_asks_any_source_for_its_releases(self):
        src = str(self.source)
        self.env["AGD_CACHE"] = str(pathlib.Path(self._tmp.name) / "empty-cache")
        self.assertEqual(self.complete("init", f"{src}@"), [f"{src}@1.0.0", f"{src}@1.1.0"])
        self.assertEqual(self.complete("init", "./missing@"), [])
        # Packs would need the source's files, which agd doesn't fetch to complete.
        self.assertEqual(self.complete("init", src, "--with", ""), [])

    def test_reads_the_project_named_by_dash_c(self):
        elsewhere = pathlib.Path(self._tmp.name)
        self.assertEqual(self.complete("-C", str(self.project), "remove", "", cwd=elsewhere), ["core", "flask"])
        self.assertEqual(self.complete("remove", "", cwd=elsewhere), [])
        self.assertEqual(self.complete("-C", ""), [":dirs"])

    def test_offers_new_releases_without_fetching_or_writing(self):
        def snapshot():
            return sorted(str(p) for root in (self.project, self.cache) for p in root.rglob("*"))

        before = snapshot()
        self.release("1.2.0")
        self.assertEqual(self.complete("update", "--to", ""), ["1.0.0", "1.1.0", "1.2.0"])
        self.assertEqual(self.complete("--offline", "update", "--to", ""), ["1.0.0", "1.1.0"])
        self.assertEqual(snapshot(), before)

    def test_bash_script_completes_through_agd(self):
        script = self.agd("completion", "bash")
        self.assertEqual(script.returncode, 0, script.stderr)

        def tab(line):
            shell = (f'{script.stdout}\nCOMP_LINE="{line}"; COMP_POINT=${{#COMP_LINE}}; _agd\n'
                     'printf "%s\\n" "${COMPREPLY[@]}"')
            result = run_bash([BASH, "-c", shell], cwd=self.project, env=self.env, capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return sorted(result.stdout.split())

        self.assertIn("complete -F _agd agd", script.stdout)
        self.assertEqual(tab("agd sta"), ["status"])
        self.assertEqual(tab("agd remove "), ["core", "flask"])
        # bash splits words at : and =, so it gets only what comes after them.
        self.assertEqual(tab("agd remove agentic-defaults:fl"), ["flask"])
        self.assertEqual(tab("agd update --to=1.1"), ["1.1.0"])

    def test_zsh_script_is_valid(self):
        script = self.agd("completion", "zsh")
        self.assertEqual(script.returncode, 0, script.stderr)
        self.assertTrue(script.stdout.startswith("#compdef agd\n"))
        if shutil.which("zsh"):
            write(self.project, "_agd", script.stdout)
            check = subprocess.run(["zsh", "-n", str(self.project / "_agd")], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_needs_a_known_shell(self):
        result = self.agd("completion", "fish")
        self.assertEqual(result.returncode, 2)
        self.assertIn("bash or zsh", result.stderr)


if __name__ == "__main__":
    unittest.main()
