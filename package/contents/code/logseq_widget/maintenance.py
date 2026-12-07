"""Looking after Logseq's database process when the widget is idle.

Either stop the process the widget started (when you're not syncing), or keep
background sync running: its login fresh, and its connection alive."""

import hashlib
import json
import os
import time

from .paths import cache_root, ensure_private_dir
from .log import log
from .processes import desktop_running
from .cli import Cli
from .graph_setup import setup
from .sync import (connection_state, explain_sync_error, find_server, RENEW_WAIT_MS, start_sync,
                   SYNC_ERROR_CODE_RE, sync_state)
from .safeguards import activity_lock, graph_recently_written


# ---- Restarting a sync session that stays disconnected ----------------------
#
# In Logseq 2.0.4 and earlier, a connection attempt cut off by the computer
# going to sleep stays "connecting" forever: no error, no retry, so sync stays
# down until the database process restarts. `sync start` can't help, because
# Logseq counts a connecting session as active and leaves it alone; `sync
# stop` closes it cleanly, and the next `sync start` connects afresh. (Logseq
# fixed this after 2.0.4: such attempts are closed after 60 seconds.) The same
# restart also helps any other way a background session can get stuck.

# Restart once the session has been seen disconnected for this long (wall
# clock, so time asleep counts; after waking, a session that doesn't come
# back is restarted at the next check)...
DOWN_BEFORE_RESTART = 4 * 60
# ...and at most this often, so being offline doesn't mean constant restarts.
RESTART_INTERVAL = 10 * 60


def _down_file(graph):
    key = hashlib.sha1(str(graph).encode("utf-8")).hexdigest()[:16]
    return os.path.join(ensure_private_dir(cache_root()), "sync-down-%s.json" % key)


def _read_down(graph):
    try:
        with open(_down_file(graph)) as f:
            data = json.load(f)
        return {k: float(data[k]) for k in ("since", "restarted") if k in data}
    except (OSError, ValueError, TypeError):
        return {}


def _write_down(graph, data):
    try:
        with open(_down_file(graph), "w") as f:
            json.dump(data, f)
    except OSError:
        pass


def clear_down(graph):
    """The session is connected: forget when it was last seen down."""
    try:
        os.remove(_down_file(graph))
    except OSError:
        pass


def note_down(graph, now=None):
    """Record that the session is disconnected; return the record."""
    now = time.time() if now is None else now
    data = _read_down(graph)
    if "since" not in data or data["since"] > now:  # missing, or the clock went back
        data["since"] = now
        _write_down(graph, data)
    return data


def should_restart(record, now=None):
    now = time.time() if now is None else now
    return (now - record["since"] >= DOWN_BEFORE_RESTART
            and now - record.get("restarted", 0) >= RESTART_INTERVAL)


def restart_sync(cli):
    """Close the stuck session and start a fresh one."""
    record = note_down(cli.graph)
    record["restarted"] = time.time()
    _write_down(cli.graph, record)
    log("maintain: sync has been disconnected for %d min; restarting it"
        % ((time.time() - record["since"]) // 60))
    cli.run(["sync", "stop"])
    result = start_sync(cli)
    if result["action"] in ("sync-started", "login-renewed"):
        result["action"] = "sync-restarted"
    return result


def keep_session_alive(cli):
    """Renew the running session's login; restart it if it stays disconnected."""
    state, _error = connection_state(cli)
    if state == "open":
        clear_down(cli.graph)
        return start_sync(cli, renewing=True)
    result = start_sync(cli, renewing=True, timeout_ms=RENEW_WAIT_MS)
    state, _error = connection_state(cli)
    if state == "open":
        clear_down(cli.graph)
        return result
    record = note_down(cli.graph)
    if state is not None and should_restart(record):
        return restart_sync(cli)
    return result


def op_maintain(cli, req):
    """Stop the widget's idle database process, or keep it syncing.

    Only processes the CLI started are touched, and nothing at all while
    Logseq Desktop is running (it may be using that process).
    """
    if not cli.graph:
        # Maintenance may run before the widget was ever opened (a panel
        # widget), so find the graph the same way setup does.
        found = setup({"cli": req.get("cli"), "appImage": req.get("appImage"), "graph": ""})
        if found["problem"] or not found["current"]:
            return {"action": "none", "reason": "no-graph"}
        cli = Cli(cli.command, found["current"])
    if desktop_running():
        return {"action": "none", "reason": "desktop-open"}
    keep_syncing = bool(req.get("backgroundSync"))
    server = find_server(cli)
    if server is None:
        if keep_syncing:
            return start_sync(cli)
        return {"action": "none", "reason": "not-running"}
    owner = server.get("owner-source")
    if owner != "cli":
        return {"action": "none", "reason": "owner-%s" % owner}
    syncing, last_error = sync_state(cli)
    if syncing is None:
        return {"action": "none", "reason": "state-unknown"}  # never act on a guess
    if keep_syncing:
        if syncing:
            # Keep the session's login fresh (Logseq won't renew it itself),
            # and restart it if it stays disconnected.
            result = keep_session_alive(cli)
            _still, last_error = sync_state(cli)
            if last_error:
                result["syncError"] = explain_sync_error(last_error)
                log("background sync error: %s" % (SYNC_ERROR_CODE_RE.search(last_error).group(1)
                                                    if SYNC_ERROR_CODE_RE.search(last_error) else "unknown"))
            return result
        return start_sync(cli)
    if syncing:
        # Someone started sync on purpose; don't cut it off.
        return {"action": "none", "reason": "syncing"}
    if graph_recently_written(cli.graph):
        return {"action": "none", "reason": "graph-busy"}  # e.g. a search index build
    lock = activity_lock(exclusive=True)
    if lock is None:
        return {"action": "none", "reason": "busy"}  # another instance is using the graph
    try:
        # Logseq Desktop may have started since the check above.
        if desktop_running():
            return {"action": "none", "reason": "desktop-open"}
        cli.run(["server", "stop"])
    finally:
        lock.close()
    log("maintain: stopped idle process")
    return {"action": "stopped"}
