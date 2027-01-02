package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

func main() {
	script, err := scriptPath()
	if err != nil {
		stop(fmt.Sprintf("agd: %v. Install agd again.", err))
	}
	bash := findBash(installedGit(syscall.HKEY_CURRENT_USER), installedGit(syscall.HKEY_LOCAL_MACHINE))
	if bash == "" {
		bash = findBash(gitOnPath())
	}
	if bash == "" {
		stop(noGit)
	}
	cmd := exec.Command(bash)
	cmd.SysProcAttr = &syscall.SysProcAttr{CmdLine: commandLine(bash, script, os.Args[1:])}
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	// Ctrl-C reaches the script too. Wait for it, since it may be saving the lock.
	signal.Notify(make(chan os.Signal, 1), os.Interrupt)
	err = cmd.Run()
	var exit *exec.ExitError
	if err != nil && !errors.As(err, &exit) {
		stop(fmt.Sprintf("agd: can't start Git Bash: %v", err))
	}
	os.Exit(cmd.ProcessState.ExitCode())
}

// stop ends with agd's own exit code for errors.
func stop(message string) {
	fmt.Fprintln(os.Stderr, message)
	os.Exit(2)
}

// scriptPath returns agd.sh next to agd.exe, also when WinGet's link to agd.exe was run.
func scriptPath() (string, error) {
	exe, err := os.Executable()
	if err != nil {
		return "", err
	}
	if exe, err = filepath.EvalSymlinks(exe); err != nil {
		return "", err
	}
	script := filepath.Join(filepath.Dir(exe), "agd.sh")
	if !isFile(script) {
		return "", fmt.Errorf("%s is missing", script)
	}
	return script, nil
}

// installedGit returns the folder that Git for Windows' installer wrote in the registry, or "".
func installedGit(root syscall.Handle) string {
	path, _ := syscall.UTF16PtrFromString(`SOFTWARE\GitForWindows`)
	name, _ := syscall.UTF16PtrFromString("InstallPath")
	var key syscall.Handle
	if syscall.RegOpenKeyEx(root, path, 0, syscall.KEY_READ, &key) != nil {
		return ""
	}
	defer syscall.RegCloseKey(key)
	var value [syscall.MAX_LONG_PATH]uint16
	var kind uint32
	size := uint32(unsafe.Sizeof(value))
	err := syscall.RegQueryValueEx(key, name, nil, &kind, (*byte)(unsafe.Pointer(&value[0])), &size)
	if err != nil || kind != syscall.REG_SZ {
		return ""
	}
	return syscall.UTF16ToString(value[:])
}

// gitOnPath returns a folder inside the Git that git.exe on PATH belongs to, or "". It asks git, since git.exe there
// may be a stand-in in another folder, as with Scoop.
func gitOnPath() string {
	out, err := exec.Command("git", "--exec-path").Output()
	if err != nil {
		return ""
	}
	return filepath.FromSlash(strings.TrimSpace(string(out)))
}
