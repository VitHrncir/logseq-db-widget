"""The TODO list: listing, filtering, adding and updating tasks."""

import json
import re

from .errors import HelperError
from .log import log
from .entities import ident_of, PRIORITY_PREFIX
from .journal import task_target_args
from .choices import choice_edn, choice_fields, CLOSED_STATUSES, load_choices, PRIORITY_SORT, set_choices, STATUS_SORT
from .request import require_id, require_text
from .blocks import MAX_NEW_TAGS
from .pages import op_raw
from .task_time import parse_hhmm, with_time


# Per task: its tags, and whether it (or the page it's on) is in Logseq's
# Recycle. Deleting in a DB graph is a soft delete: the node moves to a hidden
# Recycle page with logseq.property/deleted-at set, and `list task` still
# returns it, so the widget filters recycled tasks out itself.
TASK_META_QUERY = (
    "[:find ?e (pull ?e [:block/uuid :logseq.property/deleted-at "
    "{:block/tags [:db/id :db/ident :block/title]} "
    "{:logseq.property/status [:db/id :db/ident :block/title]} "
    "{:logseq.property/priority [:db/id :db/ident :block/title]} "
    "{:block/page [:logseq.property/deleted-at]}]) "
    ":where [?task :db/ident :logseq.class/Task] [?e :block/tags ?task]]"
)


def task_meta(cli):
    """Map task id -> {"tags": [...], "recycled": bool}. Built-in tags are left out.

    A failure here only costs tags and recycle filtering, never the task list.
    """
    try:
        rows = cli.query(TASK_META_QUERY)
    except HelperError as exc:
        log("task metadata lookup failed: %s" % (exc.code or "helper"))
        return {}
    out = {}
    for row in rows or []:
        if not (isinstance(row, list) and len(row) == 2):
            continue
        task_id, entity = row
        if not isinstance(task_id, int) or not isinstance(entity, dict):
            continue
        page = entity.get("block/page")
        recycled = bool(entity.get("logseq.property/deleted-at")) or (
            isinstance(page, dict) and bool(page.get("logseq.property/deleted-at")))
        tags = []
        for tag in entity.get("block/tags") or []:
            if not isinstance(tag, dict):
                continue
            ident = ident_of(tag.get("db/ident")) or ""
            title = tag.get("block/title")
            if ident.startswith("logseq.class/") or not isinstance(title, str) or not title:
                continue
            if all(t["id"] != tag.get("db/id") for t in tags):
                tags.append({"id": tag.get("db/id"), "title": title})
        tags.sort(key=lambda t: t["title"].lower())
        uuid = entity.get("block/uuid")
        out[task_id] = {"tags": tags, "recycled": recycled,
                        "uuid": uuid if isinstance(uuid, str) else None,
                        "status": entity.get("logseq.property/status"),
                        "priority": entity.get("logseq.property/priority")}
    return out


def tag_summary(tasks):
    """Every tag used by a task, with open and total task counts."""
    summary = {}
    for task in tasks:
        for tag in task["tags"]:
            entry = summary.setdefault(tag["id"], {"id": tag["id"], "title": tag["title"],
                                                   "open": 0, "total": 0})
            entry["total"] += 1
            if task["status"] not in CLOSED_STATUSES:
                entry["open"] += 1
    return sorted(summary.values(), key=lambda t: t["title"].lower())


def read_tasks(cli, include_closed):
    """Every task in the graph, minus deleted ones (and closed ones unless asked)."""
    data = cli.run(["list", "task"])
    items = data.get("items") if isinstance(data, dict) else None
    meta = task_meta(cli)
    tasks = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        info = meta.get(item.get("db/id"), {})
        status = choice_fields(info.get("status"), item.get("logseq.property/status"))
        priority = choice_fields(info.get("priority"), item.get("logseq.property/priority"))
        if info.get("recycled"):
            continue  # deleted: sitting in Logseq's Recycle
        if not include_closed and status["ident"] in CLOSED_STATUSES:
            continue
        tasks.append({
            "id": item.get("db/id"),
            "uuid": info.get("uuid"),
            "title": item.get("block/title") or "",
            "status": status["ident"],
            "statusId": status["id"],
            "statusTitle": status["title"],
            "priority": priority["ident"],
            "priorityId": priority["id"],
            "priorityTitle": priority["title"],
            "scheduled": item.get("logseq.property/scheduled"),
            "deadline": item.get("logseq.property/deadline"),
            "updatedAt": item.get("block/updated-at") or 0,
            "tags": info.get("tags", []),
        })
    return tasks


def op_tasks(cli, req):
    tasks = read_tasks(cli, bool(req.get("includeClosed")))
    tasks.sort(key=lambda t: (
        STATUS_SORT.get(t["status"], 5),
        PRIORITY_SORT.get(t["priority"], 4 if t["priorityId"] is not None else 5),
        t["deadline"] if isinstance(t["deadline"], (int, float)) else float("inf"),
        -(t["updatedAt"] if isinstance(t["updatedAt"], (int, float)) else 0),
    ))
    result = {"tasks": tasks, "tags": tag_summary(tasks)}
    # Choices are reloaded with every refresh, so new ones show up.
    result.update(load_choices(cli))
    return result


def edn_string_vector(values):
    # JSON string escaping is valid EDN for the characters it produces here.
    return "[" + " ".join(json.dumps(v, ensure_ascii=False) for v in values) + "]"


# Dates come as milliseconds since 1970 (the widget sends local midnight of
# the day you picked); the CLI takes them as they are.
DATE_FIELDS = (("deadline", "--deadline"), ("scheduled", "--scheduled"))


def date_args(req):
    args = []
    for key, flag in DATE_FIELDS:
        value = req.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 2 ** 53:
            raise HelperError("Invalid %s date." % key)
        args += [flag, int(value)]
    return args


# A #tag in a new task's text: #word or #[[several words]], at the start or
# after a space. Sentence punctuation right after a tag ("#work.") isn't
# part of it.
INLINE_TAG_RE = re.compile(r"(?<!\S)#(?:\[\[([^\]]+)\]\]|([^\s#\[\]]+))")
TAG_TRAILING_PUNCTUATION = ".,;:!?"


def split_inline_tags(text):
    """(text without its #tags, [tag names]), so a task's tags are tags only,
    not also words in its title."""
    found = []

    def take(match):
        name, trail = match.group(1), ""
        if name is None:
            word = match.group(2)
            name = word.rstrip(TAG_TRAILING_PUNCTUATION)
            trail = word[len(name):]
        name = name.strip()
        if not name:
            return match.group(0)  # "#" or "#!" alone: just text
        found.append(name)
        return trail

    lines = []
    for line in INLINE_TAG_RE.sub(take, text).split("\n"):
        line = re.sub(r"[ \t]{2,}", " ", line)
        line = re.sub(r" ([.,;:!?])", r"\1", line)  # "Buy milk ." -> "Buy milk."
        lines.append(line.strip())
    return "\n".join(lines).strip(), found


def unique_names(names):
    seen, out = set(), []
    for name in names:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out


def tag_block(cli, block_id, tags):
    """Attach tags to a block, creating any that don't exist yet.

    --update-tags only takes existing tags and doesn't say which one is
    missing, so after a "tag not found" each tag is tried on its own, and a
    missing one is created first."""
    try:
        cli.run(["upsert", "block", "--id", block_id, "--update-tags", edn_string_vector(tags)])
        return
    except HelperError as exc:
        if exc.code != "tag-not-found":
            raise
    created = 0
    for tag in tags:
        if len(tags) > 1:  # with one tag, that one is the missing one
            try:
                cli.run(["upsert", "block", "--id", block_id, "--update-tags", edn_string_vector([tag])])
                continue
            except HelperError as exc:
                if exc.code != "tag-not-found":
                    raise
        if created >= MAX_NEW_TAGS:
            raise HelperError("Too many new tags at once.")
        cli.run(["upsert", "tag", "--name", tag])
        created += 1
        log("created a tag for a new task")
        cli.run(["upsert", "block", "--id", block_id, "--update-tags", edn_string_vector([tag])])


def op_task_add(cli, req):
    text = require_text(req)
    tags = req.get("tags") or []
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
        raise HelperError("Invalid tags.")
    # #tags typed in the text become the task's tags, and leave the text.
    text, inline = split_inline_tags(text)
    if not text:
        raise HelperError("The task needs some text besides its tags.")
    tags = unique_names(inline + [t.strip() for t in tags])
    dates = date_args(req)  # reject a bad value before creating anything
    priority = req.get("priority")
    if isinstance(priority, str):
        priority = priority.strip()
    if priority not in (None, ""):
        choice_edn(priority, PRIORITY_PREFIX)  # reject a bad value before creating anything
    args = ["upsert", "task", "--content", text, "--status", req.get("status") or "todo"] + dates
    data = cli.run(args + task_target_args(cli, req.get("page")))
    new_ids = data.get("result") if isinstance(data, dict) else None
    new_ids = [i for i in (new_ids or []) if isinstance(i, int) and not isinstance(i, bool)]
    if (priority not in (None, "") or tags) and not new_ids:
        raise HelperError("The task was added, but Logseq didn't report its id, so its "
                          "priority and tags couldn't be set.")
    if priority not in (None, ""):
        try:
            set_choices(cli, new_ids[0], priority=priority)
        except HelperError as exc:
            raise HelperError("The task was added, but setting its priority failed: %s" % exc)
    if tags:
        # upsert task can't attach tags, so tag the new task in a second step.
        try:
            tag_block(cli, new_ids[0], tags)
        except HelperError as exc:
            raise HelperError("The task was added, but tagging it failed: %s" % exc)
    return {}


def time_span(value):
    """(start, end) minutes from {"start": "HH:MM", "end": "HH:MM" or ""}, or
    (None, None) for null (all day). Raises on anything else."""
    if value is None:
        return None, None
    if not isinstance(value, dict):
        raise HelperError("Invalid time.")
    start = parse_hhmm(value.get("start"))
    end_text = value.get("end") or ""
    end = parse_hhmm(end_text) if end_text else None
    if start is None or (end_text and end is None):
        raise HelperError("Times must be 24-hour HH:MM, like 14:30.")
    return start, end


def set_title_time(cli, block_id, span):
    """Write the time into the task's title (or take it out), which is where the
    calendar reads it from, whether typed in Logseq or picked here."""
    raw = op_raw(cli, {"id": block_id})
    if raw["hasRefs"]:
        raise HelperError("This task's title contains references, so the widget can't "
                          "add a time to it. Type the time into its title in Logseq.")
    title = raw["title"] or ""
    new = with_time(title, *span)
    if new != title:
        if not new.strip():
            raise HelperError("The task needs some text besides its time.")
        cli.run(["upsert", "block", "--id", block_id, "--content", new])


def op_task_set(cli, req):
    block_id = require_id(req)
    if not any(k in req for k in ("status", "priority", "deadline", "time")):
        raise HelperError("Nothing to change.")
    span = time_span(req["time"]) if "time" in req else None  # check before changing anything
    if "deadline" in req:
        # A due date (ms, local midnight of the day picked), or null to remove it.
        if req["deadline"] is None:
            cli.run(["upsert", "task", "--id", block_id, "--no-deadline"])
        else:
            cli.run(["upsert", "task", "--id", block_id] + date_args({"deadline": req["deadline"]}))
    if "time" in req:
        set_title_time(cli, block_id, span)
    if "status" not in req and "priority" not in req:
        return {}
    status, priority = req.get("status"), req.get("priority")
    if "status" in req and status in (None, ""):
        cli.run(["upsert", "task", "--id", block_id, "--no-status"])
    if "priority" in req and priority in (None, ""):
        cli.run(["upsert", "task", "--id", block_id, "--no-priority"])
    set_choices(cli, block_id,
                status=status if "status" in req else None,
                priority=priority if "priority" in req else None)
    return {}
