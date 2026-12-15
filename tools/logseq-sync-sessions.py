#!/usr/bin/env python3
"""Find, and close, Logseq CLI database processes and their sync sessions.

    python3 logseq-sync-sessions.py            # list, then close the CLI's sessions
    python3 logseq-sync-sessions.py --list     # only list; change nothing
    python3 logseq-sync-sessions.py --force    # also act while Logseq Desktop is open,
                                               # and end unregistered database processes
    python3 logseq-sync-sessions.py --set-e2ee-password [GRAPH]
                                               # save an encrypted graph's password for
                                               # background sync, and start sync

About --set-e2ee-password: Logseq saves the password in your keyring (the
Secret Service, as "Logseq E2EE"), locked with the current sign-in (the
refresh token in ~/logseq/auth.json, which Logseq Desktop and the CLI share).
After signing in again anywhere, the old saved password can't be unlocked and
background sync fails with "decrypt-text-by-text-password"; save it again
with this option. The password is asked for without echo and never stored by
this script.

It is handed straight to the graph's Logseq database process, which checks
it against your encryption key on Logseq's server and saves it, and is then
read back the way background sync reads it. (The CLI's own
"sync start --e2ee-password" only saves it for graphs uploaded from this
computer: a graph downloaded from sync lacks the local "encrypted" mark the
CLI checks, so on a fresh install it silently saved nothing.)

What it touches: database processes the Logseq CLI started (owner "cli"),
whether the widget or you in a terminal started them. It stops their sync first, then the process, using the CLI's own
commands so shutdown is clean.

What it never touches: Logseq Desktop's own database processes (owner
"electron"; closing the app stops those), your graphs, and your CLI login.

Exit status: 0 when no CLI-started process is left running, 1 otherwise.
"""
import argparse
import getpass
import glob
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

CACHES = ["~/.cache/logseq-db-widget/appimage-*/squashfs-root"]
LAUNCHER = "~/.local/bin/logseq"
NO_SYNC_STATES = {"stopped", "inactive"}


# --------------------------------------------------------------------------
# Finding a CLI to talk to
# --------------------------------------------------------------------------

def cli_from_unpacked(root):
    """Command for the CLI inside an unpacked AppImage (as the widget runs it)."""
    try:
        with open(os.path.join(root, "AppRun")) as f:
            program = re.search(r'BIN="\$APPDIR/([^"]+)"', f.read()).group(1)
    except (OSError, AttributeError):
        return None
    script = os.path.join(root, "resources/app.asar/js/logseq-cli.js")
    exe = os.path.join(root, program)
    if os.access(exe, os.X_OK) and os.path.exists(os.path.join(root, "resources/app.asar")):
        return [exe, script]
    return None


def find_cli(explicit):
    if explicit:
        return [os.path.expanduser(explicit)], explicit
    # 1. A copy the widgets unpacked: works whether or not Logseq is open.
    roots = []
    for pattern in CACHES:
        roots += glob.glob(os.path.expanduser(pattern))
    for root in sorted(roots, key=os.path.getmtime, reverse=True):
        command = cli_from_unpacked(root)
        if command:
            return command, root
    # 2. Logseq's launcher, for package installs only. For the AppImage it
    #    mounts the AppImage for one command, and a database process started
    #    from there breaks as soon as that command ends.
    launcher = os.path.expanduser(LAUNCHER)
    if os.access(launcher, os.X_OK) and not launcher_runs_appimage(launcher):
        return [launcher], launcher
    return None, None


def launcher_runs_appimage(launcher):
    """True if Logseq's launcher starts an AppImage (in either launcher format)."""
    with open(launcher, errors="replace") as f:
        text = f.read(4096)
    for line in text.splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        if "exec" in words and words.index("exec") + 1 < len(words):
            exe = os.path.expanduser(words[words.index("exec") + 1])
            if exe.lower().endswith(".appimage"):
                return True
            try:
                with open(exe, "rb") as f:
                    return f.read(11)[8:11] in (b"AI\x01", b"AI\x02")
            except OSError:
                return False
    return False


def cli_revision(command):
    """This CLI's build revision. Asking for it never touches a database."""
    env = dict(os.environ, ELECTRON_RUN_AS_NODE="1")
    try:
        done = subprocess.run(command + ["--version"], env=env, capture_output=True,
                              text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"^Revision:\s*(\S+)", done.stdout or "", re.M)
    return match.group(1) if match else None


def run_cli(command, *args):
    """Run one CLI command; return (data, error message)."""
    env = dict(os.environ, ELECTRON_RUN_AS_NODE="1")
    try:
        done = subprocess.run(command + ["--output=json", *args], env=env,
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        lines = (done.stderr or done.stdout or "").strip().splitlines()
        return None, lines[-1] if lines else "no output"
    if answer.get("status") != "ok":
        error = answer.get("error") or {}
        return None, error.get("message") if isinstance(error, dict) else str(error)
    return answer.get("data"), None


# --------------------------------------------------------------------------
# Looking at processes
# --------------------------------------------------------------------------

def my_processes(proc="/proc"):
    """(pid, argv, environ) for every process of this user."""
    uid = os.getuid()
    for pid in os.listdir(proc):
        if not pid.isdigit():
            continue
        base = os.path.join(proc, pid)
        try:
            if os.stat(base).st_uid != uid:
                continue
            with open(os.path.join(base, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            with open(os.path.join(base, "environ"), "rb") as f:
                environ = f.read().split(b"\0")
        except OSError:
            continue
        if argv:
            yield int(pid), argv, environ


def desktop_running(proc):
    """Same check the widget uses: is Logseq Desktop's app running?"""
    for _pid, argv, environ in my_processes(proc):
        name = os.path.basename(argv[0]).lower()
        via_electron = name.startswith("electron") and any(
            "logseq" in a.lower() for a in argv[1:] if not a.startswith("-"))
        if not (name.startswith("logseq") or via_electron):
            continue
        if b"ELECTRON_RUN_AS_NODE=1" in environ:
            continue
        if any(a.startswith("--type=") for a in argv) or "--appimage-extract" in argv:
            continue
        return True
    return False


def option(argv, name):
    if name in argv and argv.index(name) + 1 < len(argv):
        return argv[argv.index(name) + 1]
    return None


def database_processes(proc):
    """Logseq database processes (db-worker-node) running as this user."""
    found = []
    for pid, argv, environ in my_processes(proc):
        if any("db-worker-node" in a for a in argv) and option(argv, "--repo"):
            found.append({"pid": pid,
                          "repo": option(argv, "--repo"),
                          "owner": option(argv, "--owner-source") or "unknown"})
    return found


def helper_processes(proc):
    found = []
    for pid, argv, _env in my_processes(proc):
        if any(a.endswith("logseq_helper.py") for a in argv):
            found.append(pid)
    return found


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def graph_of(server):
    graph = server.get("graph")
    repo = server.get("repo") or ""
    return graph or (repo[len("logseq_db_"):] if repo.startswith("logseq_db_") else repo)


AUTH_FILE = "~/logseq/auth.json"
KEYRING_SERVICE = "Logseq E2EE"
CLI_PASSWORD_KEY = "logseq-encrypted-password"


def refresh_token():
    """The sign-in the CLI uses (Logseq Desktop shares it), or None."""
    try:
        with open(os.path.expanduser(AUTH_FILE)) as f:
            auth = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(auth, dict):
        return None
    token = auth.get("refresh-token") or auth.get("refresh_token")
    return token if isinstance(token, str) and token.strip() else None


def transit_string(text):
    """A string as Transit JSON writes it (a leading ~, ^ or ` is escaped)."""
    return "~" + text if text[:1] in ("~", "^", "`") else text


def worker_url(command, graph):
    """The address of the graph's database process started by the CLI, or None."""
    data, _error = run_cli(command, "server", "list")
    for server in (data or {}).get("servers") or []:
        if (isinstance(server, dict) and graph_of(server) == graph
                and server.get("owner-source") == "cli" and server.get("base-url")):
            return server["base-url"].rstrip("/")
    return None


def worker_call(base_url, method, args):
    """Call one of the database process's functions, as the CLI does.

    Returns (decoded result, None) or (None, (code, message)). The process
    only listens on this computer, so no proxy is used.
    """
    body = json.dumps({"method": "thread-api/" + method,
                       "argsTransit": json.dumps([transit_string(a) for a in args])}).encode()
    request = urllib.request.Request(base_url + "/v1/invoke", data=body, method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=90) as response:
            answer = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            answer = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            return None, ("http-%d" % exc.code, "HTTP %d" % exc.code)
    except (OSError, ValueError) as exc:
        return None, ("unreachable", str(exc))
    if not answer.get("ok"):
        error = answer.get("error") or {}
        code = str(error.get("code") or "").lstrip(":")
        return None, (code, str(error.get("message") or code or "failed"))
    try:
        result = json.loads(answer.get("resultTransit") or "null")
    except ValueError:
        result = None
    # A map comes as ["^ ", key, value, ...]; keywords as "~:name".
    if isinstance(result, list) and result[:1] == ["^ "]:
        pairs = result[1:]
        result = {str(pairs[i]).lstrip("~:"): pairs[i + 1] for i in range(0, len(pairs) - 1, 2)}
        for key, value in result.items():
            if isinstance(value, str) and value[:2] in ("~~", "~^", "~`"):
                result[key] = value[1:]
    return result, None


def keyring_has_password():
    """True or False if secret-tool can tell whether the keyring holds it; else None."""
    try:
        done = subprocess.run(["secret-tool", "lookup", "service", KEYRING_SERVICE,
                               "account", CLI_PASSWORD_KEY],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode == 0 and bool(done.stdout.strip())


PASSWORD_ERRORS = {
    "db-sync/invalid-e2ee-password":
        "That is not this account's encryption password (Logseq's server didn't accept it). "
        "Nothing was saved.",
    "db-sync/missing-e2ee-password":
        "Logseq has no sign-in to lock the password with. Sign in with Logseq Desktop "
        "(or `logseq login`), close it, and try again.",
}


def set_e2ee_password(command, graph, desktop, force):
    """Save the encryption password under the current sign-in, check that
    background sync can read it, and start sync."""
    if not command:
        print("No Logseq CLI found. Open the widget once so it unpacks Logseq, or pass --cli.")
        return 1
    if desktop and not force:
        print("Close Logseq Desktop first, so the password is saved for the sign-in the "
              "background sync will use (or use --force).")
        return 1
    if not graph:
        data, error = run_cli(command, "graph", "list")
        graphs = (data or {}).get("graphs") or []
        if error or len(graphs) != 1:
            print("Name the graph: --set-e2ee-password GRAPH (graphs: %s)"
                  % (", ".join(graphs) if graphs else error))
            return 1
        graph = graphs[0]
    token = refresh_token()
    if not token:
        print("Not signed in: %s has no sign-in. Sign in with Logseq Desktop (or "
              "`logseq login`), close it, and try again." % AUTH_FILE)
        return 1
    password = getpass.getpass("Encryption password for %s: " % graph)
    if not password:
        print("No password entered; nothing changed.")
        return 1

    # Starts the graph's database process (if needed) with the sync settings
    # and sign-in, without starting sync yet.
    _data, error = run_cli(command, "--graph=" + graph, "sync", "status")
    base_url = worker_url(command, graph)
    if not base_url:
        print("Couldn't reach the database process of %s%s. Nothing was saved."
              % (graph, ": " + error if error else ""))
        return 1

    _result, failure = worker_call(base_url, "verify-and-save-e2ee-password", [token, password])
    if failure:
        code, message = failure
        password = None
        print(PASSWORD_ERRORS.get(code) or "Logseq couldn't save it: %s" % message)
        return 1

    # Read it back as background sync will: from the keyring (or Logseq's
    # fallback file), unlocked with the current sign-in.
    result, failure = worker_call(base_url, "get-e2ee-password", [token])
    readable = isinstance(result, dict) and result.get("password") == password
    password = None
    if not readable:
        in_keyring = keyring_has_password()
        print("Logseq accepted the password, but background sync can't read it back%s."
              % (" (%s)" % failure[1] if failure else ""))
        if in_keyring is False:
            print("It isn't in your keyring: saving there failed, and Logseq's fallback "
                  "file isn't read while the keyring is running. Check that the keyring "
                  "(KDE Wallet or GNOME Keyring) is unlocked and accepts new entries, then "
                  "try again.")
        elif in_keyring:
            print("It is in your keyring but can't be unlocked, so it was probably saved "
                  "under a different sign-in. Sign in again with Logseq Desktop, close it, "
                  "and try again.")
        else:
            print("Install secret-tool (sudo dnf install libsecret) to let this script "
                  "check your keyring.")
        return 1

    _data, error = run_cli(command, "--graph=" + graph, "sync", "start")
    if error:
        print("Saved, and background sync can read it, but sync didn't start: %s" % error)
        return 1
    print("Saved for the current sign-in, checked that background sync can read it, "
          "and sync started for %s." % graph)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--list", action="store_true", help="only list; change nothing")
    parser.add_argument("--force", action="store_true",
                        help="act even while Logseq Desktop is open, and end unregistered "
                             "CLI database processes")
    parser.add_argument("--cli", help="path of a logseq CLI to use")
    parser.add_argument("--set-e2ee-password", nargs="?", const="", metavar="GRAPH",
                        help="save an encrypted graph's password for background sync "
                             "(asks for it), then start sync")
    parser.add_argument("--proc", default="/proc", help=argparse.SUPPRESS)  # for tests
    args = parser.parse_args()

    command, source = find_cli(args.cli)
    desktop = desktop_running(args.proc)
    if args.set_e2ee_password is not None:
        return set_e2ee_password(command, args.set_e2ee_password, desktop, args.force)
    print("Logseq Desktop:", "running" if desktop else "not running")
    print("CLI used:", source or "none found (process list only)")

    servers = []
    revision = cli_revision(command) if command else None
    if command:
        data, error = run_cli(command, "server", "list")
        if error:
            print("Could not list database processes through the CLI:", error)
        else:
            servers = [s for s in (data or {}).get("servers", []) if isinstance(s, dict)]

    print("\nDatabase processes registered with Logseq:")
    if not servers:
        print("  none")
    for server in servers:
        graph = graph_of(server)
        state = "-"
        # Any command that reaches a database process first makes Logseq shut
        # down processes from a different Logseq version, the app's included.
        # So a process from another version is listed, but never queried.
        server["_differs"] = bool(revision and server.get("revision")
                                  and server.get("revision") != revision)
        if server["_differs"]:
            state = "not checked (runs a different Logseq version than this CLI)"
        elif command:
            data, error = run_cli(command, "--graph=" + graph, "sync", "status")
            state = (str(data.get("ws-state")).lstrip(":") if data else "unknown (%s)" % error)
        server["_sync"] = state
        print("  graph %-24s owner %-9s pid %-8s sync %s"
              % (graph, server.get("owner-source"), server.get("pid", "?"), state))

    registered = {s.get("pid") for s in servers}
    strays = [p for p in database_processes(args.proc) if p["pid"] not in registered]
    if strays:
        print("\nDatabase processes NOT registered with Logseq (left over, or a different root):")
        for p in strays:
            print("  repo %-26s owner %-9s pid %s" % (p["repo"], p["owner"], p["pid"]))
    helpers = helper_processes(args.proc)
    if helpers:
        print("\nWidget helper processes running right now:", ", ".join(map(str, helpers)))

    cli_servers = [s for s in servers if s.get("owner-source") == "cli"]
    if args.list:
        return 0 if not cli_servers else 1
    if desktop and not args.force:
        if cli_servers:
            print("\nLogseq Desktop is running and may be using these processes, so nothing "
                  "was changed.\nClose Logseq Desktop and run this again, or use --force.")
        return 0 if not cli_servers else 1

    print()
    for server in cli_servers:
        graph = graph_of(server)
        state = server.get("_sync", "")
        if server.get("_differs") and desktop:
            print("Left alone: %s runs a different Logseq version while Logseq Desktop is "
                  "open. Restart Logseq Desktop first." % graph)
            continue
        if not server.get("_differs") and state and state.split(" ")[0] not in NO_SYNC_STATES:
            _data, error = run_cli(command, "--graph=" + graph, "sync", "stop")
            print("Stopping sync for %s: %s" % (graph, "done" if not error else error))
        _data, error = run_cli(command, "--graph=" + graph, "server", "stop")
        print("Stopping database process for %s: %s" % (graph, "done" if not error else error))
    for server in servers:
        if server.get("owner-source") != "cli":
            print("Left alone (owner %s): %s. Closing Logseq Desktop stops it."
                  % (server.get("owner-source"), graph_of(server)))

    for p in strays:
        if p["owner"] == "electron":
            print("Left alone (Logseq Desktop's): pid %s" % p["pid"])
        elif args.force:
            os.kill(p["pid"], signal.SIGTERM)
            print("Asked unregistered process %s (%s) to exit" % (p["pid"], p["repo"]))
        else:
            print("Unregistered process %s (%s) left running; use --force to end it"
                  % (p["pid"], p["repo"]))
    if strays and args.force:
        time.sleep(3)

    # Check what is still running.
    remaining = []
    if command:
        data, error = run_cli(command, "server", "list")
        if not error:
            remaining = [s for s in (data or {}).get("servers", [])
                         if isinstance(s, dict) and s.get("owner-source") == "cli"]
    alive_strays = [p for p in database_processes(args.proc)
                    if p["owner"] == "cli" and p["pid"] not in registered]
    if remaining or alive_strays:
        print("\nStill running:", ", ".join([graph_of(s) for s in remaining]
                                            + ["pid %s" % p["pid"] for p in alive_strays]))
        return 1
    print("\nNo CLI database processes or sync sessions are running.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
