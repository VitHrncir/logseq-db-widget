"""The system's date format: which locale formats dates in this session.

KDE's Region & Language settings keep a separate date format (for example
English messages with Czech dates) in ~/.config/plasma-localerc, and Plasma
exports it as LC_TIME when you log in. Qt formats dates by LC_TIME, but only
for its default locale, which Plasma or an application may have pinned to the
language instead; so the widget works out the date locale itself and formats
dates with it explicitly.
"""

import os
import re

# A locale name as Qt accepts it: "cs", "cs_CZ", "es_419".
LOCALE_NAME_RE = re.compile(r"^[A-Za-z]{2,3}(_(?:[A-Za-z]{2}|\d{3}))?$")


def normalize_locale(value):
    """"cs_CZ.UTF-8@euro" -> "cs_CZ"; "" for C, POSIX or anything unusable."""
    name = str(value or "").strip().split(".", 1)[0].split("@", 1)[0]
    if name in ("C", "POSIX") or not LOCALE_NAME_RE.match(name):
        return ""
    return name


def plasma_formats(key, config_home=None):
    """A value from the [Formats] group of KDE's plasma-localerc, or None."""
    home = config_home or os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    try:
        with open(os.path.join(home, "plasma-localerc"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    group = None
    for line in lines:
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[Formats]" and "=" in line:
            name, value = line.split("=", 1)
            # KConfig may mark keys, e.g. "LC_TIME[$e]".
            if name.split("[", 1)[0].strip() == key:
                return value.strip()
    return None


def time_locale(environ=None, config_home=None):
    """The locale that formats dates here, e.g. "cs_CZ", or "" if unknown.

    Same order as Qt and Plasma: LC_ALL overrides everything; then the date
    format from KDE's settings (read from its file, so a change applies
    without logging out); then LC_TIME; then the language (LANG).
    """
    env = os.environ if environ is None else environ
    for value in (env.get("LC_ALL"),
                  plasma_formats("LC_TIME", config_home),
                  env.get("LC_TIME"),
                  plasma_formats("LANG", config_home),
                  env.get("LANG")):
        name = normalize_locale(value)
        if name:
            return name
    return ""
