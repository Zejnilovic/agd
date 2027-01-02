package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCommandLineQuotesEveryArgument(t *testing.T) {
	got := commandLine(`C:\Program Files\Git\bin\bash.exe`, `C:\Tools\agd.sh`, []string{"init", `a "b"`, `C:\kits\`, "", "@1.0.0"})
	want := `"C:\Program Files\Git\bin\bash.exe" "C:\\Tools\\agd.sh" "init" "a \"b\"" "C:\\kits\\" "" "@1.0.0"`
	if got != want {
		t.Errorf("got  %s\nwant %s", got, want)
	}
}

func TestFindBashGoesUpToTheFolderGitIsIn(t *testing.T) {
	root := filepath.Join(t.TempDir(), "My Git")
	core := filepath.Join(root, "mingw64", "libexec", "git-core")
	mkdir(t, core)
	touch(t, filepath.Join(root, "bin", "bash.exe"))
	touch(t, filepath.Join(root, "usr", "bin", "bash.exe"))
	want := filepath.Join(root, "bin", "bash.exe")
	for _, start := range []string{root, core} {
		if got := findBash("", filepath.Join(root, "missing", "folder"), start); got != want {
			t.Errorf("from %s: got %q, want %q", start, got, want)
		}
	}
}

// Windows' own bash.exe, which starts WSL, and other lone ones have no usr\bin\bash.exe beside them.
func TestFindBashTakesOnlyGitForWindows(t *testing.T) {
	root := t.TempDir()
	touch(t, filepath.Join(root, "bin", "bash.exe"))
	if got := findBash(root); got != "" {
		t.Errorf("got %q, want none", got)
	}
}

func TestWithoutGitTheMessageSaysHowToInstallIt(t *testing.T) {
	if !strings.Contains(noGit, "winget install --id Git.Git") {
		t.Errorf("no install command in %q", noGit)
	}
}

func mkdir(t *testing.T, dir string) {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
}

func touch(t *testing.T, file string) {
	t.Helper()
	mkdir(t, filepath.Dir(file))
	if err := os.WriteFile(file, nil, 0o755); err != nil {
		t.Fatal(err)
	}
}
