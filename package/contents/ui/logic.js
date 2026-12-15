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

// The day and week views: each day's tasks placed on the hours shown.
// hours: { start, end }, whole hours, both shown (7 and 15: 07:00 to the end
// of the 15:00 hour). A task's time is the first time in its title; a span
// ("08:30 - 11:30") covers its whole length, a single time half an hour, and
// a span ending before it starts runs to midnight.
var SINGLE_TIME_MINUTES = 30;

function hourRange(hours) {
    var start = Math.max(0, Math.min(23, Math.floor(hours.start)));
    var end = Math.max(start, Math.min(23, Math.floor(hours.end)));
    return { start: start, end: end, count: end - start + 1 };
}

// { start, end } in minutes since midnight, or null for an all-day task.
function taskMinutes(task) {
    var t = findTime(task.title);
    if (!t)
        return null;
    var toMinutes = function (text) {
        var parts = text.split(":");
        return parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10);
    };
    var start = toMinutes(t.start);
    var end = t.end ? toMinutes(t.end) : start + SINGLE_TIME_MINUTES;
    if (end <= start)
        end = t.end ? 24 * 60 : start + SINGLE_TIME_MINUTES;
    return { start: start, end: Math.min(end, 24 * 60) };
}

// One day: { allDay: [task], earlier: [task], later: [task], items: [item] }.
// Tasks wholly before or after the hours shown go to earlier and later; the
// others are items { task, start, end, top, height, lane, lanes }, with top
// and height in hours from the first hour shown (cut to the hours shown),
// and side-by-side lanes where tasks overlap.
function dayTimeline(dayTasks, hours) {
    var range = hourRange(hours);
    var from = range.start * 60, to = (range.end + 1) * 60;
    var out = { allDay: [], earlier: [], later: [], items: [] };
    var i;
    for (i = 0; i < dayTasks.length; ++i) {
        var span = taskMinutes(dayTasks[i]);
        if (span === null)
            out.allDay.push(dayTasks[i]);
        else if (span.end <= from)
            out.earlier.push(dayTasks[i]);
        else if (span.start >= to)
            out.later.push(dayTasks[i]);
        else
            out.items.push({ task: dayTasks[i], start: span.start, end: span.end,
                             top: (Math.max(span.start, from) - from) / 60,
                             height: (Math.min(span.end, to) - Math.max(span.start, from)) / 60,
                             lane: 0, lanes: 1 });
    }
    out.items.sort(function (a, b) { return a.start - b.start || b.end - a.end; });
    // Overlapping tasks share their group's width: each takes the first lane
    // free at its start, and the group is as wide as its most lanes.
    var group = [], laneEnds = [], groupEnd = -1;
    var closeGroup = function () {
        for (var g = 0; g < group.length; ++g)
            group[g].lanes = laneEnds.length;
        group = [];
        laneEnds = [];
    };
    for (i = 0; i < out.items.length; ++i) {
        var item = out.items[i];
        if (item.start >= groupEnd)
            closeGroup();
        var lane = 0;
        while (lane < laneEnds.length && laneEnds[lane] > item.start)
            ++lane;
        laneEnds[lane] = item.end;
        item.lane = lane;
        group.push(item);
        groupEnd = Math.max(groupEnd, item.end);
    }
    closeGroup();
    return out;
}

function hourText(hour) {
    return (hour < 10 ? "0" : "") + hour + ":00";
}

// The days shown in the week view: shownDays is a string of day numbers
// (0 is Sunday, as in Date.getDay()), e.g. "12345" for Monday to Friday.
// None ticked shows them all.
function shownWeekDays(selectedDay, firstDayOfWeek, shownDays) {
    var start = weekStart(selectedDay, firstDayOfWeek);
    var all = [], out = [];
    for (var d = 0; d < 7; ++d) {
        var day = addDays(start, d);
        all.push(day);
        if (String(shownDays).indexOf(String(day.getDay())) !== -1)
            out.push(day);
    }
    return out.length > 0 ? out : all;
}

// The day and week views: a dayTimeline for each day shown, and whether any
// day has all-day, earlier or later tasks (those get a band of their own).
function timelines(tasks, days, hours) {
    var out = { days: [], allDay: false, earlier: false, later: false };
    for (var d = 0; d < days.length; ++d) {
        var day = dayTimeline(tasksOnDay(tasks, days[d]), hours);
        out.days.push(day);
        out.allDay = out.allDay || day.allDay.length > 0;
        out.earlier = out.earlier || day.earlier.length > 0;
        out.later = out.later || day.later.length > 0;
    }
    return out;
}

// The tasks the TODO list shows: all of them, or in the calendar's month
// view the selected day's. The day and week views have their own timeline.
function listedTasks(tasks, mode, span, selectedDay) {
    return mode !== "calendar" ? tasks
         : span === "month" ? tasksOnDay(tasks, selectedDay) : [];
}

// How a priority is coloured: "negative", "neutral", "disabled", "text" (a
// priority you added) or "" (none).
function priorityTone(key) {
    if (!key)
        return "";
    if (key === "urgent" || key === "high")
        return "negative";
    if (key === "medium")
        return "neutral";
    if (key === "low")
        return "disabled";
    return "text";
}
