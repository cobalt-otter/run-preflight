"""Bounded, offline observations from the running process and its local Git worktree."""
import os
import stat
import re
import subprocess
import threading
from pathlib import Path

GIT_TIMEOUT = 2.0
GIT_OUTPUT_LIMIT = 256 * 1024
CONFIG_LIMIT = 256 * 1024
MAX_ANCESTORS = 64


def finding(status, source, detail, suggestion="", **fields):
    return dict(status=status, source=source, detail=detail, suggestion=suggestion, **fields)


def git_environment():
    # Pass only process-launch essentials. Do not inherit credential, trace, helper,
    # repository-selection or injected Git configuration environment variables.
    env = {key: os.environ[key] for key in
           ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")
           if key in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return env


def git_result(argv, cwd, sample=False, prefix_limit=8):
    """Return (exit code or None, a bounded prefix); never relay child diagnostics."""
    output = bytearray()
    exceeded = threading.Event()
    try:
        with subprocess.Popen(argv, cwd=cwd, env=git_environment(),
                              stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              stdout=subprocess.PIPE if sample else subprocess.DEVNULL) as proc:
            def drain():
                count = 0
                while True:
                    chunk = proc.stdout.read(8192)
                    if not chunk:
                        return
                    count += len(chunk)
                    if len(output) < prefix_limit:
                        output.extend(chunk[:prefix_limit - len(output)])
                    if count > GIT_OUTPUT_LIMIT:
                        exceeded.set()
                        proc.kill()
                        return

            reader = None
            if sample:
                reader = threading.Thread(target=drain, daemon=True)
                reader.start()
            try:
                code = proc.wait(timeout=GIT_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                code = None
            if reader:
                reader.join(timeout=GIT_TIMEOUT)
                if reader.is_alive() or exceeded.is_set():
                    code = None
            return code, bytes(output)
    except (OSError, ValueError):
        return None, b""


def locate_git(target):
    for depth, directory in enumerate((target, *target.parents)):
        if depth >= MAX_ANCESTORS:
            return None, "The directory search reached its depth limit."
        marker = directory / ".git"
        try:
            mode = marker.lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError:
            return None, "Git directory metadata is inaccessible."
        if not stat.S_ISDIR(mode):
            return None, "This Git metadata layout requires a separate worktree inspection."
        return directory, ""
    return None, ""


def installed_git(root):
    """Ignore relative PATH entries and executables inside the inspected repository."""
    name = "git.exe" if os.name == "nt" else "git"
    for entry in os.get_exec_path()[:128]:
        folder = Path(entry)
        if not folder.is_absolute() or (os.name == "nt" and str(folder).startswith("\\\\")):
            continue
        try:
            candidate = (folder / name).resolve(strict=True)
            if not candidate.is_relative_to(root) and candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        except (OSError, RuntimeError):
            continue
    return None


def ordinary_index(git_dir):
    # Reading a split index can update sharedindex.* mtimes even with optional
    # locks disabled. Detect the layout before Git opens the index.
    try:
        with os.scandir(git_dir) as entries:
            for count, entry in enumerate(entries, 1):
                if count > 256 or entry.name.startswith("sharedindex."):
                    return False
        index = git_dir / "index"
        if index.exists():
            info = index.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 16 * 1024 * 1024:
                return False
        for relative in ("commondir", "config.worktree", "objects/info/alternates"):
            if os.path.lexists(git_dir / relative):
                return False
    except OSError:
        return False
    return True


def inspect_git(target, checks):
    root, reason = locate_git(target)
    if root is None:
        checks["git_repo"] = finding("unknown" if reason else "blocked", "local_metadata",
                                     reason or "No working-tree .git directory was found.",
                                     "Select an ordinary Git working tree.")
        return
    git_dir = root / ".git"
    config = git_dir / "config"
    try:
        info = config.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > CONFIG_LIMIT:
            return
    except OSError:
        return
    git = installed_git(root)
    if not git:
        checks["git_repo"] = finding("unknown", "local_metadata",
                                     "A .git directory exists. Git is unavailable.",
                                     "Use an installed Git executable on PATH.")
        return
    # Check key names in the direct file from outside the target worktree. Do not
    # follow includes or request remote URLs, command values or credential data.
    neutral = Path(root.anchor)
    config_cmd = [git, "config", "--no-includes", "--file", str(config), "--name-only"]
    layout_keys = r"^(include\.|includeif\.|extensions\.|core\.worktree$)"
    layout, _ = git_result(config_cmd + ["--get-regexp", layout_keys], neutral)
    if layout != 1:
        checks["git_repo"] = finding("unknown", "local_git_config",
                                    "The Git layout or direct configuration requires separate inspection.",
                                    "Review includes, repository extensions and worktree configuration.")
        return
    version_code, version = git_result([git, "--version"], neutral, True, 64)
    match = re.match(rb"git version (\d+)\.(\d+)", version)
    if version_code != 0 or not match or tuple(map(int, match.groups())) < (2, 39):
        checks["git_repo"] = finding("unknown", "local_git", "A supported Git version was not detected.",
                                    "Use Git 2.39 or newer for local Git checks.")
        return
    # Git for Windows treats relative executable names differently. The executable
    # above is resolved once by the caller's PATH; these invocations use no shell.
    common = [git, "--no-pager", "--no-optional-locks", "--git-dir=" + str(git_dir),
              "-c", "core.fsmonitor=false",
              "-c", "core.hooksPath=" + os.devnull, "-c", "core.untrackedCache=false",
              "-c", "core.splitIndex=false", "-c", "core.preloadIndex=false",
              "-c", "core.attributesFile=" + os.devnull, "-c", "core.excludesFile=" + os.devnull,
              "-c", "protocol.allow=never"]
    code, result = git_result(common + ["rev-parse", "--is-inside-work-tree"], root, True)
    if code != 0 or result.strip() != b"true":
        return
    checks["git_repo"] = finding("verified", "local_git",
                                "Git recognized the enclosing working tree.")
    origin, _ = git_result(config_cmd + ["--get-regexp", r"^remote\.origin\.url$"], neutral)
    if origin == 0:
        checks["git_remote"] = finding("verified", "local_git_config",
                                      "A local origin URL key exists. Its value was withheld.")
    elif origin == 1:
        checks["git_remote"] = finding("blocked", "local_git_config",
                                      "The direct local configuration has no origin URL key.",
                                      "Confirm the intended repository in your Git client.")
    unsafe = r"^(filter\.|fsmonitor\.|core\.(splitindex|alternaterefscommand)$|diff\..*\.(command|textconv)$)"
    guard, _ = git_result(config_cmd + ["--get-regexp", unsafe], neutral)
    if guard != 1 or not ordinary_index(git_dir):
        checks["git_status"] = finding("unknown", "local_git_guard",
                                      "The repository requires a separate tracked status inspection.",
                                      "Review split indexes, filters, external drivers and repository limits.")
        return
    code, result = git_result(common + ["status", "--porcelain=v1", "-z", "-uno",
                                        "--ignore-submodules=all", "--no-renames"], root, True)
    if code != 0:
        return
    dirty = bool(result)
    if not dirty:
        # Status with submodules ignored omits staged gitlink changes too.
        # Compare just the index with HEAD (or the empty tree for an unborn HEAD).
        cached, _ = git_result(common + ["diff", "--cached", "--quiet", "--no-ext-diff",
                                         "--no-textconv", "--no-renames", "--ignore-submodules=none",
                                         "--"], root)
        if cached not in (0, 1):
            return
        dirty = cached == 1
    scope = "index and tracked files; untracked files and submodule working trees excluded"
    checks["git_status"] = finding("verified", "local_git",
                                  "Git reports %s (%s)." % ("dirty" if dirty else "clean", scope))


def inspect_local(target, expect_cwd, show_paths=False):
    checks = {"process": finding("verified", "running_process",
                                "The local CLI is executing. Network reachability was not probed."),
              "network": finding("unknown", "offline_policy", "No network probe was made.",
                                 "Use a separately authorized connectivity check if needed."),
              "write_capability": finding("unknown", "read_only_policy",
                                         "No write operation was attempted.",
                                         "Consult an actual scoped write receipt if a task requires writes.")}
    try:
        cwd = Path.cwd()
        matches = expect_cwd is None or os.path.samefile(cwd, expect_cwd)
    except (OSError, ValueError):
        cwd = None
        matches = False
    checks["cwd"] = finding("verified" if matches else "blocked", "process_cwd",
                            ("The process working directory matches the expectation." if expect_cwd
                             else "The process working directory was observed.") if matches
                            else "The expected process working directory could not be matched.",
                            "" if matches else "Start the CLI in the expected directory.")
    if show_paths and cwd:
        checks["cwd"]["observed"] = str(cwd)
    for key in ("git_repo", "git_status", "git_remote"):
        checks[key] = finding("unknown", "local_probe", "Insufficient local Git evidence.",
                              "Use an accessible ordinary Git working tree and retry.")
    try:
        target = Path(target).resolve(strict=True)
        if not target.is_dir():
            raise NotADirectoryError()
    except (OSError, RuntimeError, ValueError):
        checks["path"] = finding("blocked", "local_metadata",
                                 "The target directory is missing, inaccessible, or not a directory.",
                                 "Supply an existing directory with --target.")
        checks["read_capability"] = finding("unknown", "local_probe", "Target enumeration was skipped.",
                                           "Check the target path.")
        return checks
    checks["path"] = finding("verified", "local_metadata", "The target resolves to a directory.")
    if show_paths:
        checks["path"]["observed"] = str(target)
    try:
        with os.scandir(target) as entries:
            next(entries, None)
        checks["read_capability"] = finding("verified", "directory_enumeration",
                                           "The CLI enumerated the target directory (up to one entry).")
    except OSError:
        checks["read_capability"] = finding("blocked", "directory_enumeration",
                                           "The CLI could not enumerate the target directory.",
                                           "Review the directory access granted to this process.")
        return checks
    inspect_git(target, checks)
    return checks
