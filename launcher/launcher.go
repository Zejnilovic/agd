// agd.exe starts agd on Windows from PowerShell and CMD, which can't run a bash script, and gives WinGet the .exe it
// needs. It runs agd.sh, a release's bin/agd in the same folder, with the Git Bash of Git for Windows, and ends with
// its exit code. Everything agd does stays in that script.
package main

import (
	"os"
	"path/filepath"
	"strings"
)

const noGit = `agd: can't find Git for Windows, and agd needs its Git Bash. Install it, then open a new terminal:
  winget install --id Git.Git --exact
If Git is installed, put the folder of its git.exe on your PATH.`

// findBash returns bin\bash.exe of the Git for Windows that one of the folders is in, or "". Its usr\bin\bash.exe
// must be there too, which tells it from Windows' own bash.exe, the one that starts WSL.
func findBash(folders ...string) string {
	for _, dir := range folders {
		for dir != "" {
			bash := filepath.Join(dir, "bin", "bash.exe")
			if isFile(bash) && isFile(filepath.Join(dir, "usr", "bin", "bash.exe")) {
				return bash
			}
			up := filepath.Dir(dir)
			if up == dir {
				break
			}
			dir = up
		}
	}
	return ""
}

func isFile(path string) bool {
	info, err := os.Stat(path)
	return err == nil && info.Mode().IsRegular()
}

// commandLine quotes the arguments for Git Bash, which reads a command line by rules of its own (build_argv in
// Cygwin's dcrt0.cc), not by those os/exec writes for: it expands *, ~ and {a,b}, and reads @file, unless they are in
// quotes, and in quotes a backslash escapes a backslash or a quote.
func commandLine(bash, script string, args []string) string {
	line := `"` + bash + `"`
	escape := strings.NewReplacer(`\`, `\\`, `"`, `\"`)
	for _, arg := range append([]string{script}, args...) {
		line += ` "` + escape.Replace(arg) + `"`
	}
	return line
}
