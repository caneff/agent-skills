"""The Needs-you cards Chris dismissed, kept in a file the board owns. The board never
writes to drain's records or worker panes: a dismissal only hides a card from the page."""

import json
import os
import threading
from pathlib import Path

LOCK = threading.Lock()


def dismissed_file():
    """`$DRAIN_BOARD_DISMISSED_FILE`, else `~/.cache/agent-skills/drain-board-dismissed.json`,
    so a dismissal survives a board restart."""
    raw = os.environ.get("DRAIN_BOARD_DISMISSED_FILE")
    return Path(raw or "~/.cache/agent-skills/drain-board-dismissed.json").expanduser()


def load():
    """The set of dismissed card keys. A missing file is the empty set; a file that exists
    but cannot be read as a list of strings raises `OSError` or `ValueError`: an unreadable
    record is never taken as "nothing dismissed" and then overwritten by the next dismissal."""
    try:
        raw = json.loads(dismissed_file().read_text())
    except FileNotFoundError:
        return set()
    if not isinstance(raw, list) or not all(isinstance(k, str) for k in raw):
        raise ValueError(f"{dismissed_file()} is not a list of card keys")
    return set(raw)


def load_or_empty():
    """`load()` for the page: a file that cannot be read hides nothing (every card shows)."""
    try:
        return load()
    except (OSError, ValueError):
        return set()


def add(keys):
    """Dismiss `keys`, written whole through a temp file. Raises `OSError` or `ValueError`
    when the file cannot be read or written, and writes nothing then."""
    with LOCK:
        merged = load() | set(keys)
        target = dismissed_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(sorted(merged)))
        tmp.replace(target)


def version():
    """What changes when the file does, so an open page is updated at once."""
    try:
        st = dismissed_file().stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None
