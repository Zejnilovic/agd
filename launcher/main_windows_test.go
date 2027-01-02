package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// These tests build agd.exe and run it with the Git Bash on this computer.

// A script that shows what reached it: its folder, its arguments and its input. It ends with exit code 7.
const echo = `#!/usr/bin/env bash
cygpath -w "$PWD"
printf '%s\0' "$@"
cat
exit 7
`

// install puts agd.exe and a script, as agd.sh, in a folder with a space and non-ASCII letters in its name.
func install(t *testing.T, script string) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "Žluťoučký kůň")
	mkdir(t, dir)
	exe := filepath.Join(dir, "agd.exe")
	if out, err := exec.Command("go", "build", "-o", exe, ".").CombinedOutput(); err != nil {
		t.Fatalf("go build: %v\n%s", err, out)
	}
	if err := os.WriteFile(filepath.Join(dir, "agd.sh"), []byte(script), 0o644); err != nil {
		t.Fatal(err)
	}
	return exe
}

func realAgd(t *testing.T) string {
	t.Helper()
	script, err := os.ReadFile(filepath.Join("..", "bin", "agd"))
	if err != nil {
		t.Fatal(err)
	}
	return string(script)
}

func run(t *testing.T, cmd *exec.Cmd) (stdout, stderr string, code int) {
	t.Helper()
	var out, errs bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errs
	err := cmd.Run()
	var exit *exec.ExitError
	if err != nil && !errors.As(err, &exit) {
		t.Fatal(err)
	}
	return out.String(), errs.String(), cmd.ProcessState.ExitCode()
}

func TestArgumentsFolderInputAndExitCodePassThrough(t *testing.T) {
	exe := install(t, echo)
	folder := filepath.Join(t.TempDir(), "můj projekt")
	touch(t, filepath.Join(folder, "a.txt")) // so that an unquoted * would match something
	args := []string{"init", "", "two words", "*", "?.txt", "{a,b}", "[a]", "~", "@a.txt", "$HOME", "%PATH%", "`id`",
		`"`, `'`, `it's "quoted"`, `\`, `\\`, `\"`, `C:\kits\my kit\`, `\\server\share`, "/c/kits", "příliš", "two\nlines", "--", "-C"}
	cmd := exec.Command(exe, args...)
	cmd.Dir = folder
	cmd.Stdin = strings.NewReader("typed text")
	out, stderr, code := run(t, cmd)
	if code != 7 {
		t.Errorf("exit code %d, want 7: %s", code, stderr)
	}
	pwd, rest, _ := strings.Cut(out, "\n")
	got := strings.Split(rest, "\x00")
	if input := got[len(got)-1]; input != "typed text" {
		t.Errorf("input %q", input)
	}
	if got = got[:len(got)-1]; !slices.Equal(got, args) {
		t.Errorf("arguments\ngot  %q\nwant %q", got, args)
	}
	// Compared as folders, since Windows also has short names, such as RUNNER~1.
	want, _ := os.Stat(folder)
	if is, err := os.Stat(strings.TrimSpace(pwd)); err != nil || !os.SameFile(is, want) {
		t.Errorf("folder %q, want %q", pwd, folder)
	}
}

// WinGet puts a link to agd.exe on PATH, in another folder than the script.
func TestRunsThroughALink(t *testing.T) {
	link := filepath.Join(t.TempDir(), "agd.exe")
	if err := os.Symlink(install(t, echo), link); err != nil {
		t.Skip("this user can't make links: ", err)
	}
	if out, stderr, code := run(t, exec.Command(link, "status")); code != 7 || !strings.Contains(out, "status\x00") {
		t.Errorf("exit code %d, output %q, %s", code, out, stderr)
	}
}

func TestAMissingScriptIsAnError(t *testing.T) {
	exe := install(t, echo)
	if err := os.Remove(filepath.Join(filepath.Dir(exe), "agd.sh")); err != nil {
		t.Fatal(err)
	}
	if _, stderr, code := run(t, exec.Command(exe)); code != 2 || !strings.Contains(stderr, "agd.sh") {
		t.Errorf("exit code %d, %q", code, stderr)
	}
}

func TestPowerShellAndCmdRunAgdByName(t *testing.T) {
	exe := install(t, realAgd(t))
	t.Setenv("PATH", filepath.Dir(exe)+";"+os.Getenv("PATH"))
	want, _, code := run(t, exec.Command(exe, "--version"))
	if code != 0 || !strings.HasPrefix(want, "agd ") {
		t.Fatalf("exit code %d, %q", code, want)
	}
	for _, shell := range [][]string{{"cmd", "/c", "agd --version"}, {"powershell", "-NoProfile", "-Command", "agd --version"}} {
		out, stderr, code := run(t, exec.Command(shell[0], shell[1:]...))
		if code != 0 || strings.TrimSpace(out) != strings.TrimSpace(want) {
			t.Errorf("%s: exit code %d, %q %s", shell[0], code, out, stderr)
		}
	}
}

func TestInstallsAndRemovesAKitByItsWindowsPath(t *testing.T) {
	exe := install(t, realAgd(t))
	base := t.TempDir()
	kit, project := filepath.Join(base, "my-kit"), filepath.Join(base, "my project")
	mkdir(t, project)
	skill := filepath.Join(".claude", "skills", "tdd", "SKILL.md")
	touch(t, filepath.Join(kit, "kit", skill))
	if err := os.WriteFile(filepath.Join(kit, "packs.txt"), []byte("pack core\n  .claude/skills/tdd/\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	t.Setenv("AGD_CACHE", filepath.Join(base, "cache"))
	for _, args := range [][]string{{"init", "-q"}, {"add", "-A"},
		{"-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-q", "-m", "1.0.0"}, {"tag", "v1.0.0"}} {
		cmd := exec.Command("git", args...)
		cmd.Dir = kit
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
	}
	for _, args := range [][]string{{"init", kit}, {"status", "--check"}, {"verify"}} {
		if out, stderr, code := run(t, exec.Command(exe, append([]string{"-C", project}, args...)...)); code != 0 {
			t.Fatalf("agd %v: exit code %d\n%s%s", args, code, out, stderr)
		}
	}
	if _, err := os.Stat(filepath.Join(project, skill)); err != nil {
		t.Error(err)
	}
	if out, stderr, code := run(t, exec.Command(exe, "-C", project, "uninstall", "--yes")); code != 0 {
		t.Fatalf("agd uninstall: exit code %d\n%s%s", code, out, stderr)
	}
	if _, err := os.Stat(filepath.Join(project, skill)); !os.IsNotExist(err) {
		t.Errorf("the skill is still there: %v", err)
	}
}

// install.ps1 with its downloads taken from a folder. It changes the user's Path, so this runs only in CI.
func TestInstallScriptInstallsAndUpdates(t *testing.T) {
	if os.Getenv("CI") == "" {
		t.Skip("it changes this user's Path")
	}
	exe := install(t, realAgd(t))
	served, local := t.TempDir(), t.TempDir()
	sums := ""
	for _, arch := range []string{"x64", "arm64"} {
		var data bytes.Buffer
		archive := zip.NewWriter(&data)
		for _, name := range []string{"agd.exe", "agd.sh"} {
			content, err := os.ReadFile(filepath.Join(filepath.Dir(exe), name))
			if err != nil {
				t.Fatal(err)
			}
			file, err := archive.Create(name)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := file.Write(content); err != nil {
				t.Fatal(err)
			}
		}
		if err := archive.Close(); err != nil {
			t.Fatal(err)
		}
		name := "agd-9.9.9-windows-" + arch + ".zip"
		sums += fmt.Sprintf("%x  %s\n", sha256.Sum256(data.Bytes()), name)
		if err := os.WriteFile(filepath.Join(served, name), data.Bytes(), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("LOCALAPPDATA", local)
	t.Setenv("SERVED", served)
	serve := func(sums string) {
		if err := os.WriteFile(filepath.Join(served, "SHA256SUMS"), []byte(sums), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	// A function goes before a command of the same name. The script runs as the docs show it, through iex.
	powershell := func(after string) (string, string, int) {
		return run(t, exec.Command("powershell", "-NoProfile", "-Command", `
function Invoke-WebRequest { param($Uri, $OutFile, [switch]$UseBasicParsing) Copy-Item (Join-Path $env:SERVED ($Uri -split '/')[-1]) $OutFile -ErrorAction Stop }
Get-Content -Raw ..\install.ps1 | Invoke-Expression
`+after))
	}
	dir := filepath.Join(local, "Programs", "agd")

	serve(strings.Repeat("0", 64) + "  agd-9.9.9-windows-x64.zip\n" + strings.Repeat("0", 64) + "  agd-9.9.9-windows-arm64.zip\n")
	if _, stderr, _ := powershell(""); !strings.Contains(stderr, "checksum") {
		t.Errorf("a wrong checksum gives %q", stderr)
	}
	if _, err := os.Stat(dir); !os.IsNotExist(err) {
		t.Errorf("a wrong checksum installed something: %v", err)
	}

	serve(sums)
	for range 2 { // the second time, it updates
		out, stderr, code := powershell(`
"on Path here: " + (agd --version)
"times in the user's Path: " + @([Environment]::GetEnvironmentVariable("Path", "User") -split ";" -eq "$env:LOCALAPPDATA\Programs\agd").Count`)
		if code != 0 || !strings.Contains(out, "on Path here: agd ") || !strings.Contains(out, "times in the user's Path: 1") {
			t.Errorf("exit code %d\n%s%s", code, out, stderr)
		}
	}
}
