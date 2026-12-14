"""A time of day in a task's title: "14:00", or a span "14:00 - 15:30".

Logseq has no due time, only a due date. With the KDE calendar on, a time
in the title gives the task's calendar entry a start (and, with a span, an
end) on its due date; without one the entry stays all day. The widget's
date picker writes the time into the title too, so a time typed in the
widget, typed in Logseq, or picked in the widget are all the same thing.

24-hour times only; the hour may have one digit ("9:30"). The span's dash
may be a hyphen, an en dash or an em dash, with or without spaces. The first time in the title
counts.
"""

import re

TIME_RE = re.compile(
    r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)"
    r"(?:\s*[-\u2013\u2014]\s*([01]?\d|2[0-3]):([0-5]\d))?(?![\d:])")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def find_time(title):
    """(start minutes, end minutes or None, match) for the title's time, or None."""
    match = TIME_RE.search(title or "")
    if not match:
        return None
    start = int(match.group(1)) * 60 + int(match.group(2))
    end = int(match.group(3)) * 60 + int(match.group(4)) if match.group(3) else None
    return start, end, match


def _tidy(text):
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" ([.,;:!?])", r"\1", text)
    return text.strip()


def without_time(title):
    """The title with its time taken out (for the calendar entry's name)."""
    found = find_time(title)
    if not found:
        return title
    match = found[2]
    return _tidy(title[:match.start()] + title[match.end():])


def parse_hhmm(value):
    """Minutes since midnight from "HH:MM", or None if it isn't one."""
    match = HHMM_RE.match(value.strip()) if isinstance(value, str) else None
    return int(match.group(1)) * 60 + int(match.group(2)) if match else None


def format_span(start, end=None):
    text = "%02d:%02d" % divmod(start, 60)
    return text + (" - %02d:%02d" % divmod(end, 60) if end is not None else "")


def with_time(title, start, end=None):
    """The title with its time set to start (- end), or removed if start is None.

    An existing time is replaced where it stands; a new one goes at the end."""
    found = find_time(title)
    span = format_span(start, end) if start is not None else ""
    if found:
        match = found[2]
        return _tidy(title[:match.start()] + span + title[match.end():])
    return _tidy(title + (" " + span if span else ""))
