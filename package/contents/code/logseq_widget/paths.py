"""The widget's folders: its cache (~/.cache/logseq-db-widget) and its data
(~/.local/share/logseq-db-widget, for the calendar file)."""

import os


def ensure_private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def cache_root():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "logseq-db-widget")


def data_root():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "logseq-db-widget")
