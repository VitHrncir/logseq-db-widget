"""Showing tasks with a due date in the KDE calendar.

The widget writes those tasks, from the graphs you pick, to one iCalendar
file (~/.local/share/logseq-db-widget/logseq-tasks.ics). Added to KDE's
calendar as an "iCal Calendar File", it shows in the clock's calendar, Merkuro
and KOrganizer, and KDE reloads it whenever it changes. It only goes one way:
the file is rewritten from Logseq every time, so change tasks in Logseq.

Tasks without a due date (Logseq's Deadline property) are left out. Deleted
tasks are left out too; done and canceled ones are kept, marked as such.

Several widgets can share the file: each one says which graphs it wants, and
the file holds every graph any of them picked. Each graph's tasks are kept
in a small snapshot, so a graph doesn't have to be read again while nothing
about it changed. Reading a graph that no Logseq process has open means
starting one; the widget stops it again afterwards.
"""

import datetime
import fcntl
import hashlib
import json
import os
import time

from .errors import HelperError
from .paths import data_root, ensure_private_dir
from .log import log
from .task_time import find_time, without_time
from .processes import desktop_running
from .cli import Cli
from .tasks import read_tasks
from .sync import find_server, sync_state
from .safeguards import activity_lock, graph_recently_written, guard_versions


CALENDAR_NAME = "logseq-tasks.ics"
# A widget that hasn't said what it wants for this long (removed from the
# panel, say) no longer counts.
SELECTION_TTL = 7 * 24 * 3600
# After the widget stops a process it started to read a graph, file writes
# this soon after are the process shutting down, not changes.
STOP_GRACE = 30

STATUS_MAP = {
    "logseq.property/status.done": "COMPLETED",
    "logseq.property/status.canceled": "CANCELLED",
    "logseq.property/status.doing": "IN-PROCESS",
    "logseq.property/status.in-review": "IN-PROCESS",
}
# iCalendar: 1 is the highest priority, 5 medium, 9 the lowest.
PRIORITY_MAP = {
    "logseq.property/priority.urgent": 1,
    "logseq.property/priority.high": 2,
    "logseq.property/priority.medium": 5,
    "logseq.property/priority.low": 9,
}


def calendar_path():
    return os.path.join(data_root(), CALENDAR_NAME)


def _state_dir():
    return ensure_private_dir(os.path.join(data_root(), "calendar"))


def _key(graph):
    return hashlib.sha1(str(graph).encode("utf-8")).hexdigest()[:16]


def _snapshot_path(graph):
    return os.path.join(_state_dir(), "graph-%s.json" % _key(graph))


def _read_json(path, default):
    try:
        with open(path) as f:
            value = json.load(f)
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError):
        return default


def _write_atomically(path, text):
    """Replace a file in one step, so readers never see half of it."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class _Lock:
    """Held while the shared selection or the calendar file is changed."""

    def __enter__(self):
        ensure_private_dir(data_root())
        self.handle = open(os.path.join(_state_dir(), "calendar.lock"), "w")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.handle.close()


# ---- Which graphs: every widget's choice ------------------------------------

def update_selection(instance, graphs, now=None):
    """Record this widget's graphs (None: it no longer wants any); return all."""
    now = now or time.time()
    path = os.path.join(_state_dir(), "selection.json")
    selection = _read_json(path, {})
    if graphs is None:
        selection.pop(instance, None)
    else:
        selection[instance] = {"graphs": graphs, "seen": now}
    selection = {k: v for k, v in selection.items()
                 if isinstance(v, dict) and now - (v.get("seen") or 0) < SELECTION_TTL}
    _write_atomically(path, json.dumps(selection, indent=1, sort_keys=True))
    wanted = []
    for entry in selection.values():
        for graph in entry.get("graphs") or []:
            if isinstance(graph, str) and graph not in wanted:
                wanted.append(graph)
    return sorted(wanted, key=str.lower)


# ---- Reading a graph's tasks ------------------------------------------------

def graph_files_mtime(graph):
    """Newest modification time of the graph's database files, or None."""
    root = os.path.expanduser(os.environ.get("LOGSEQ_WIDGET_GRAPHS", "~/logseq/graphs"))
    folder = os.path.join(root, str(graph))
    # Encoded folder names: fall back to every graph (any change counts).
    top = folder if os.path.isdir(folder) else root
    newest = None
    for dirpath, _dirs, files in os.walk(top):
        for name in files:
            if ".sqlite" not in name:
                continue
            try:
                mtime = os.stat(os.path.join(dirpath, name)).st_mtime
            except OSError:
                continue
            newest = mtime if newest is None else max(newest, mtime)
    return newest


def due_tasks(cli):
    """The graph's tasks that have a due date, as kept in its snapshot."""
    out = []
    for task in read_tasks(cli, include_closed=True):
        due = task.get("deadline")
        if not isinstance(due, (int, float)) or isinstance(due, bool):
            continue  # no due date: not in the calendar
        out.append({
            "id": task["id"],
            "uuid": task.get("uuid"),
            "title": task["title"],
            "status": task["status"],
            "statusTitle": task["statusTitle"],
            "priority": task["priority"],
            "deadline": int(due),
            "updatedAt": task["updatedAt"] if isinstance(task["updatedAt"], (int, float)) else 0,
            "tags": [t["title"] for t in task.get("tags") or []],
        })
    return out


def refresh_graph(command, graph, own_graph):
    """Read the graph's due tasks into its snapshot, if anything can have changed.

    Returns "read" or "unchanged". A graph with no Logseq process can only
    have changed if its files did, so it isn't read (which would start a
    process) unless they did.
    """
    cli = Cli(command, graph)
    path = _snapshot_path(graph)
    snapshot = _read_json(path, {})
    server = find_server(cli)
    if server is None and snapshot.get("graph") == graph:
        files = graph_files_mtime(graph)
        quiet_until = snapshot.get("unchangedUntil")
        if files is not None and isinstance(quiet_until, (int, float)) and files <= quiet_until:
            return "unchanged"
    if graph != own_graph:
        guard_versions(command, graph)  # never restart the app's process
    in_use = activity_lock(exclusive=False)
    try:
        tasks = due_tasks(cli)
    finally:
        in_use.close()
    unchanged_until = None
    if server is None:
        # We started a process just for this; stop it again, as the widget
        # does with its own when idle (never while Logseq Desktop runs).
        if graph != own_graph and _stop_started_process(cli):
            # Its last writes while shutting down don't count as changes.
            unchanged_until = time.time() + STOP_GRACE
    _write_atomically(path, json.dumps({"graph": graph, "read": time.time(),
                                        "unchangedUntil": unchanged_until, "tasks": tasks}))
    return "read"


def _stop_started_process(cli):
    if desktop_running():
        return False
    server = find_server(cli)
    if server is None:
        return True
    if server.get("owner-source") != "cli":
        return False
    syncing, _error = sync_state(cli)
    if syncing is not False or graph_recently_written(cli.graph):
        return False  # syncing, unknown, or busy (an index build, say)
    lock = activity_lock(exclusive=True)
    if lock is None:
        return False  # another widget is using it right now
    try:
        if desktop_running():
            return False
        cli.run(["server", "stop"])
    finally:
        lock.close()
    log("calendar: stopped the process started to read a graph")
    return True


# ---- The iCalendar file -----------------------------------------------------

def _escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line):
    """Split a content line into pieces of at most 75 bytes (RFC 5545)."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return line + "\r\n"
    pieces, start, limit = [], 0, 75
    while start < len(data):
        end = min(start + limit, len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:
            end -= 1  # don't split a character
        pieces.append(data[start:end].decode("utf-8"))
        start, limit = end, 74  # continuation lines start with a space
    return "\r\n ".join(pieces) + "\r\n"


def _utc(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _due_lines(ms, title=""):
    """DTSTART and DUE. KDE places a to-do on the calendar by its start, so
    both are set.

    A time in the title (14:00, or 14:00 - 15:30) puts the entry at that time
    on the due date; otherwise a due date at local midnight is a whole day,
    and one with a time of its own is at that time."""
    local = datetime.datetime.fromtimestamp(ms / 1000)
    found = find_time(title)
    if found:
        start_min, end_min, _match = found
        day = datetime.datetime(local.year, local.month, local.day)
        start = day + datetime.timedelta(minutes=start_min)
        end = start if end_min is None else day + datetime.timedelta(minutes=end_min)
        if end < start:
            end += datetime.timedelta(days=1)  # 22:00 - 01:00 ends the next day
        return ["DTSTART:" + _utc(start.timestamp() * 1000), "DUE:" + _utc(end.timestamp() * 1000)]
    if (local.hour, local.minute, local.second) == (0, 0, 0):
        day = local.strftime("%Y%m%d")
        return ["DTSTART;VALUE=DATE:" + day, "DUE;VALUE=DATE:" + day]
    return ["DTSTART:" + _utc(ms), "DUE:" + _utc(ms)]


def logseq_block_url(graph, uuid):
    from urllib.parse import quote
    return "logseq://graph/%s?block-id=%s" % (quote(graph, safe=""), quote(uuid, safe=""))


def todo_lines(graph, task):
    title = task.get("title") or ""
    uid = task.get("uuid") or "%s-%s" % (_key(graph), task.get("id"))
    stamp = task.get("updatedAt") or task["deadline"]
    lines = ["BEGIN:VTODO",
             "UID:%s@logseq-db-widget" % _escape(uid),
             "DTSTAMP:" + _utc(stamp),
             "LAST-MODIFIED:" + _utc(stamp),
             # The time is shown by the calendar; the name needn't repeat it.
             "SUMMARY:" + _escape(without_time(title) or title)]
    lines += _due_lines(task["deadline"], title)
    status = STATUS_MAP.get(task.get("status"), "NEEDS-ACTION")
    lines.append("STATUS:" + status)
    if status == "COMPLETED":
        lines += ["COMPLETED:" + _utc(stamp), "PERCENT-COMPLETE:100"]
    if task.get("priority") in PRIORITY_MAP:
        lines.append("PRIORITY:%d" % PRIORITY_MAP[task["priority"]])
    lines.append("CATEGORIES:" + ",".join(_escape(c) for c in [graph] + list(task.get("tags") or [])))
    description = "Logseq graph: %s" % graph
    if task.get("status") not in STATUS_MAP and task.get("statusTitle") \
            and task.get("status") != "logseq.property/status.todo":
        description += "\nStatus: %s" % task["statusTitle"]  # your own statuses
    lines.append("DESCRIPTION:" + _escape(description))
    if task.get("uuid"):
        lines.append("URL:" + logseq_block_url(graph, task["uuid"]))
    lines.append("END:VTODO")
    return lines


def build_calendar(snapshots):
    """The whole file, from (graph, tasks) pairs. Same tasks, same bytes."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logseq DB widget//Tasks//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:Logseq tasks"]
    entries = []
    for graph, tasks in snapshots:
        for task in tasks:
            entries.append((task["deadline"], (task.get("title") or "").lower(), str(task.get("uuid")),
                            graph, task))
    entries.sort(key=lambda e: e[:4])
    for _due, _title, _uid, graph, task in entries:
        lines += todo_lines(graph, task)
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) for line in lines)


def write_calendar(graphs):
    """Write the file from the graphs' snapshots; True if it changed."""
    snapshots, keep = [], set()
    for graph in graphs:
        path = _snapshot_path(graph)
        keep.add(os.path.basename(path))
        snapshot = _read_json(path, {})
        if snapshot.get("graph") == graph:
            snapshots.append((graph, snapshot.get("tasks") or []))
    # Snapshots of graphs nobody wants any more.
    for name in os.listdir(_state_dir()):
        if name.startswith("graph-") and name.endswith(".json") and name not in keep:
            try:
                os.remove(os.path.join(_state_dir(), name))
            except OSError:
                pass
    path = calendar_path()
    if not graphs and not os.path.exists(path):
        return False  # never turned on: don't create a file
    text = build_calendar(snapshots)
    try:
        with open(path, encoding="utf-8", newline="") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    _write_atomically(path, text)
    return True


# ---- The request ------------------------------------------------------------

def op_calendar(cli, req):
    """Update the calendar file. cli is None when the feature is off."""
    instance = str(req.get("instance") or "default")
    enabled = bool(req.get("enabled")) and cli is not None
    graphs = []
    for graph in req.get("graphs") or []:
        if isinstance(graph, str) and graph and graph not in graphs:
            graphs.append(graph)
    with _Lock():
        update_selection(instance, graphs if enabled else None)
    errors, read = {}, []
    if enabled:
        own = cli.graph
        for graph in graphs:
            try:
                if refresh_graph(cli.command, graph, own) == "read":
                    read.append(graph)
            except HelperError as exc:
                log("calendar: reading a graph failed: %s" % (exc.code or "helper"))
                errors[graph] = str(exc)
    with _Lock():
        wanted = update_selection(instance, graphs if enabled else None)
        changed = write_calendar(wanted)
    count = sum(len(_read_json(_snapshot_path(g), {}).get("tasks") or []) for g in wanted)
    log("calendar: %d graph(s), %d read, %d task(s)%s" % (
        len(wanted), len(read), count, ", file updated" if changed else ""))
    return {"file": calendar_path(), "graphs": wanted, "tasks": count,
            "changed": changed, "errors": errors}
