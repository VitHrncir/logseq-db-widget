"""Looking at this user's running processes.

Used to tell whether Logseq Desktop is open, and whether a folder is still in
use by a running program."""

import os
import signal
import time

from .log import log


APPIMAGE_MOUNT_PREFIX = b"/tmp/.mount_"


def my_processes(proc=None):
    """(argv, environ) of every process of this user; argv and environ as bytes lists."""
    for _pid, argv, environ in my_processes_by_pid(proc):
        yield argv, environ


def my_processes_by_pid(proc=None):
    """(pid, argv, environ) of every process of this user."""
    proc = proc or os.environ.get("LOGSEQ_WIDGET_PROC", "/proc")
    uid = os.getuid()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return
    for pid in pids:
        base = os.path.join(proc, pid)
        try:
            if os.stat(base).st_uid != uid:
                continue
            with open(os.path.join(base, "cmdline"), "rb") as f:
                argv = [a for a in f.read().split(b"\0") if a]
            with open(os.path.join(base, "environ"), "rb") as f:
                environ = f.read().split(b"\0")
        except OSError:
            continue
        if argv:
            yield int(pid), argv, environ


def folder_in_use(folder, proc=None):
    """True if one of this user's processes was started from inside folder."""
    prefix = os.path.join(folder, "").encode()
    for argv, _environ in my_processes(proc):
        if any(a.startswith(prefix) for a in argv[:3]):
            return True
    return False


def desktop_running(proc=None):
    """True if Logseq Desktop's app (not a CLI or database process) is running.

    When it starts, Logseq Desktop reuses any live database process for the
    graph, including one the CLI started, which keeps its "cli" label. So the
    process can't tell us whether the app is using it, and the widget must
    leave it alone whenever the app is running.
    """
    for argv, environ in my_processes(proc):
        name = os.path.basename(argv[0].decode("utf-8", "replace")).lower()
        # Usually Logseq's own binary; some distributions (Arch's AUR, for
        # one) run it with the system Electron and Logseq's app.asar instead.
        via_electron = name.startswith("electron") and any(
            b"logseq" in a.lower() for a in argv[1:] if not a.startswith(b"-"))
        if not (name.startswith("logseq") or via_electron):
            continue
        if b"ELECTRON_RUN_AS_NODE=1" in environ:
            continue  # the CLI, or a database process
        if any(a.startswith(b"--type=") for a in argv) or b"--appimage-extract" in argv:
            continue  # an Electron helper process, or an unpacking AppImage
        return True
    return False


def stranded_workers(proc=None):
    """PIDs of CLI-started database processes whose program files are gone.

    Running Logseq's launcher for an AppImage mounts the AppImage in a
    temporary folder for just that one command. A database process the CLI
    starts from there outlives the command and loses its files when the folder
    is unmounted: it keeps its graph registered but can no longer answer, so
    every later command waits for it and fails, and Logseq Desktop, which
    reuses a running database process, can't open that graph either."""
    found = []
    for pid, argv, environ in my_processes_by_pid(proc):
        if b"ELECTRON_RUN_AS_NODE=1" not in environ:
            continue
        if not any(b"db-worker-node" in a for a in argv[1:3]):
            continue
        try:
            owner = argv[argv.index(b"--owner-source") + 1]
        except (ValueError, IndexError):
            continue
        exe = argv[0]
        if owner == b"cli" and exe.startswith(APPIMAGE_MOUNT_PREFIX) and not os.path.exists(exe):
            found.append(pid)
    return found


def stop_stranded_workers(proc=None, wait=3.0):
    """Stop the database processes stranded_workers finds; return their PIDs."""
    pids = stranded_workers(proc)
    for pid in pids:
        log("stopping database process %d: its program files are gone" % pid)
        _signal(pid, signal.SIGTERM)
    deadline = time.monotonic() + wait
    for pid in pids:
        while _alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        if _alive(pid):
            _signal(pid, signal.SIGKILL)
    return pids


def _signal(pid, sig):
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _alive(pid):
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:  # a child of ours that exited but was not yet reaped
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True
