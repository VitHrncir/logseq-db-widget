.pragma library

var STATUS_DONE = "logseq.property/status.done";
var STATUS_TODO = "logseq.property/status.todo";
var STATUS_CANCELED = "logseq.property/status.canceled";
var PAGE_LINK_SCHEME = "logseq-page:";

// Date formats for due and scheduled dates. "system" (the default) follows
// KDE's Region & Language date format; the others are fixed Qt patterns.
var DATE_PATTERNS = {
    "iso": "yyyy-MM-dd",
    "dmy-dots": "dd.MM.yyyy",
    "dmy-slashes": "dd/MM/yyyy",
    "mdy": "MM/dd/yyyy"
};

// The Qt date pattern for a setting, or "" for the system's own format.
function datePattern(mode, custom) {
    if (mode === "custom") {
        var c = String(custom || "").trim();
        return c.length > 0 ? c : DATE_PATTERNS["iso"];
    }
    return DATE_PATTERNS[mode] || "";
}

// Choices for the settings page; labels show what each looks like.
function dateFormatOptions(systemLabel, customLabel) {
    var sample = new Date(2026, 10, 18); // 18 November 2026
    var options = [{ value: "system", text: systemLabel }];
    ["iso", "dmy-dots", "dmy-slashes", "mdy"].forEach(function (key) {
        options.push({ value: key, text: Qt.formatDate(sample, DATE_PATTERNS[key]) });
    });
    options.push({ value: "custom", text: customLabel });
    return options;
}

// Whether a task's status or priority is the given choice. Choices you add
// in Logseq have only an id; built-ins have an ident too.
function sameChoice(taskId, taskIdent, choice) {
    if (!choice)
        return false;
    if (choice.id !== null && choice.id !== undefined && taskId === choice.id)
        return true;
    return !!choice.ident && taskIdent === choice.ident;
}

// Icon for the sync marker (Breeze names, available in most icon themes).
function syncIcon(state) {
    switch (state) {
    case "cloud": return "state-ok";
    case "uploading":
    case "saving": return "state-sync";
    case "local": return "state-offline";
    case "local-only": return "drive-harddisk";
    case "failed": return "state-error";
    }
    return "state-information";
}

function isDone(status) {
    return status === STATUS_DONE;
}

function isClosed(status) {
    return status === STATUS_DONE || status === STATUS_CANCELED;
}

function escapeMarkdownText(text) {
    return String(text).replace(/([\\\[\]])/g, "\\$1");
}

// Block titles are Logseq-flavored Markdown, and may come from other people
// (shared graphs, pasted text). Before Qt renders them:
//   - raw HTML is escaped, so it can't hide where a link goes or load images;
//   - images become plain text, so displaying a note never fetches anything;
// then [[Page]] references become links the widget can follow.
function toMarkdown(title) {
    if (!title)
        return "";
    var s = String(title)
        .replace(/</g, "\\<")       // no raw HTML or autolinks
        .replace(/!\[/g, "\\![");  // ![alt](url) and ![alt][ref] stay text
    return s.replace(/\[\[([^\[\]\n]+)\]\]/g, function (match, name) {
        var target = encodeURIComponent(name).replace(/[()]/g, function (c) {
            return "%" + c.charCodeAt(0).toString(16).toUpperCase();
        });
        return "[" + escapeMarkdownText(name) + "](" + PAGE_LINK_SCHEME + target + ")";
    });
}

// Graph text shown in places that auto-detect rich text (combo boxes, menus,
// tooltips, placeholders). A zero-width space after "<" stops Qt from
// treating it as HTML, without changing how it looks.
function plain(text) {
    return String(text === undefined || text === null ? "" : text).replace(/</g, "<\u200b");
}

// Only web and mail links open from the widget; file:, custom app handlers
// and the like are refused.
function isSafeExternalLink(link) {
    return /^(https?:\/\/|mailto:)/i.test(String(link));
}

// What a hovered link will do, for its tooltip.
function describeLink(link) {
    var page = pageFromLink(link);
    if (page.length > 0)
        return "[[" + page + "]]";
    return String(link);
}

function pageFromLink(link) {
    if (link.indexOf(PAGE_LINK_SCHEME) !== 0)
        return "";
    return decodeURIComponent(link.substring(PAGE_LINK_SCHEME.length));
}

function priorityKey(ident) {
    if (!ident)
        return "";
    var i = ident.lastIndexOf(".");
    return i >= 0 ? ident.substring(i + 1) : ident;
}

function logseqUrl(graph, page) {
    if (!graph)
        return "";
    var url = "logseq://graph/" + encodeURIComponent(graph);
    if (page)
        url += "?page=" + encodeURIComponent(page);
    return url;
}

// How a tag is written in a task's text: #tag, or #[[two words]] when the
// name has spaces or characters a bare tag can't hold.
function tagMarkup(title) {
    var name = String(title).replace(/^#/, "").trim();
    return /^[^\s#\[\]]+$/.test(name) ? "#" + name : "#[[" + name + "]]";
}

// True if the text already tags the task with this tag.
function textHasTag(text, title) {
    var lower = String(text).toLowerCase();
    var name = String(title).toLowerCase();
    var bare = "#" + name;
    var i = lower.indexOf(bare);
    while (i !== -1) {
        var before = i === 0 ? " " : lower.charAt(i - 1);
        var after = lower.charAt(i + bare.length);
        if (/\s/.test(before) && (after === "" || /[\s,.;:!?]/.test(after)))
            return true;
        i = lower.indexOf(bare, i + 1);
    }
    return lower.indexOf("#[[" + name + "]]") !== -1;
}

// The tag picker's list: tags that have tasks, alphabetically, with the tag
// being viewed first. A query keeps only names containing it.
function pickerTags(summary, currentId, query) {
    var q = String(query || "").trim().replace(/^#/, "").toLowerCase();
    var current = null;
    var rest = [];
    for (var i = 0; i < summary.length; ++i) {
        var t = summary[i];
        if (!(t.total > 0))
            continue;
        if (t.id === currentId)
            current = t;
        else
            rest.push(t);
    }
    rest.sort(function (a, b) {
        var x = a.title.toLowerCase(), y = b.title.toLowerCase();
        return x.localeCompare(y);
    });
    var out = current ? [current].concat(rest) : rest;
    if (q.length === 0)
        return out;
    return out.filter(function (t) {
        return t.title.toLowerCase().indexOf(q) !== -1;
    });
}

// A time of day in a task's title, for the KDE calendar: "14:00", or a span
// "14:00 - 15:30" (24-hour; any dash). The helper reads it the same way
// (task_time.py); the first time in the title counts.
var TIME_RE = /(^|[^\d:])((?:[01]?\d|2[0-3]):[0-5]\d)(?:\s*[-\u2013\u2014]\s*((?:[01]?\d|2[0-3]):[0-5]\d))?(?![\d:])/;

function padTime(text) {
    var parts = String(text).trim().split(":");
    return (parts[0].length === 1 ? "0" : "") + parts[0] + ":" + parts[1];
}

// { start: "HH:MM", end: "HH:MM" or "" } for the title's time, or null.
function findTime(title) {
    var m = TIME_RE.exec(String(title || ""));
    if (!m)
        return null;
    return { start: padTime(m[2]), end: m[3] ? padTime(m[3]) : "" };
}

function isTime(text) {
    return /^([01]?\d|2[0-3]):[0-5]\d$/.test(String(text).trim());
}

function formatSpan(start, end) {
    return padTime(start) + (end && String(end).trim().length > 0 ? " - " + padTime(end) : "");
}

// The title with its time set (an existing one replaced where it stands, a
// new one added at the end), or taken out when start is empty.
function withTime(title, start, end) {
    title = String(title || "");
    var span = start && String(start).trim().length > 0 ? formatSpan(start, end) : "";
    var m = TIME_RE.exec(title);
    var out;
    if (m) {
        var at = m.index + m[1].length;
        out = title.slice(0, at) + span + title.slice(m.index + m[0].length);
    } else {
        out = span.length > 0 ? title.replace(/\s+$/, "") + " " + span : title;
    }
    return out.replace(/[ \t]{2,}/g, " ").replace(/ ([.,;:!?])/g, "$1").trim();
}

// ---- Days (the TODO calendar view and the date pickers) --------------------

function sameDay(a, b) {
    return !!a && !!b && a.getFullYear() === b.getFullYear()
           && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function dayKey(date) {
    return date.getFullYear() + "-" + (date.getMonth() + 1) + "-" + date.getDate();
}

function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

// The day a task sits on in the calendar view: its due date, or else its
// scheduled date; null for neither.
function taskDay(task) {
    var ms = typeof task.deadline === "number" ? task.deadline
           : typeof task.scheduled === "number" ? task.scheduled : null;
    return ms === null ? null : startOfDay(new Date(ms));
}

// Marks for MonthGrid from tasks: { "y-m-d": { count, open, overdue } }.
// Overdue: an open task due before today.
function dayMarks(tasks, today) {
    var marks = {};
    var start = startOfDay(today || new Date()).getTime();
    for (var i = 0; i < tasks.length; ++i) {
        var day = taskDay(tasks[i]);
        if (day === null)
            continue;
        var key = dayKey(day);
        var m = marks[key] || { count: 0, open: 0, overdue: false };
        m.count += 1;
        if (!isClosed(tasks[i].status)) {
            m.open += 1;
            if (typeof tasks[i].deadline === "number" && day.getTime() < start)
                m.overdue = true;
        }
        marks[key] = m;
    }
    return marks;
}

// Minutes since midnight of the time in a title, or -1 (all day first).
function timeOrder(title) {
    var t = findTime(title);
    if (!t)
        return -1;
    var parts = t.start.split(":");
    return parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10);
}

// The first day of the week holding date, for the locale's first weekday.
function weekStart(date, firstDayOfWeek) {
    var d = startOfDay(date);
    var back = (d.getDay() - firstDayOfWeek + 7) % 7;
    return new Date(d.getFullYear(), d.getMonth(), d.getDate() - back);
}

function addDays(date, n) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + n);
}

function tasksOnDay(tasks, day) {
    var out = [];
    for (var i = 0; i < tasks.length; ++i) {
        if (sameDay(taskDay(tasks[i]), day))
            out.push(tasks[i]);
    }
    out.sort(function (a, b) {
        return timeOrder(a.title) - timeOrder(b.title);
    });
    return out;
}

// What the TODO list shows, as entries: { kind: "task", task },
// { kind: "header", text, day } or { kind: "empty", text }.
//   list: every task.  month: the selected day's tasks.
//   week: each day of the week, with its tasks or "nothing".
//   day:  all-day tasks, then the hours (at least 8:00 to 18:00) with theirs.
function calendarEntries(tasks, mode, span, selectedDay, firstDayOfWeek, labels) {
    var out = [];
    var i;
    if (mode !== "calendar") {
        for (i = 0; i < tasks.length; ++i)
            out.push({ kind: "task", task: tasks[i] });
        return out;
    }
    if (span === "week") {
        var start = weekStart(selectedDay, firstDayOfWeek);
        for (var d = 0; d < 7; ++d) {
            var day = addDays(start, d);
            out.push({ kind: "header", text: labels.dayTitle(day), day: day });
            var dayTasks = tasksOnDay(tasks, day);
            if (dayTasks.length === 0)
                out.push({ kind: "empty", text: labels.nothing });
            for (i = 0; i < dayTasks.length; ++i)
                out.push({ kind: "task", task: dayTasks[i] });
        }
        return out;
    }
    var onDay = tasksOnDay(tasks, selectedDay);
    if (span !== "day") {
        for (i = 0; i < onDay.length; ++i)
            out.push({ kind: "task", task: onDay[i] });
        return out;
    }
    var allDay = [], byHour = {}, first = 8, last = 18;
    for (i = 0; i < onDay.length; ++i) {
        var minutes = timeOrder(onDay[i].title);
        if (minutes < 0) {
            allDay.push(onDay[i]);
            continue;
        }
        var hour = Math.floor(minutes / 60);
        (byHour[hour] = byHour[hour] || []).push(onDay[i]);
        first = Math.min(first, hour);
        last = Math.max(last, hour);
    }
    if (allDay.length > 0) {
        out.push({ kind: "header", text: labels.allDay, day: selectedDay });
        for (i = 0; i < allDay.length; ++i)
            out.push({ kind: "task", task: allDay[i] });
    }
    for (var h = first; h <= last; ++h) {
        out.push({ kind: "hour", text: (h < 10 ? "0" : "") + h + ":00" });
        var inHour = byHour[h] || [];
        for (i = 0; i < inHour.length; ++i)
            out.push({ kind: "task", task: inHour[i] });
    }
    return out;
}
