"""Whether a merge must wait because it would change scripts under a live run (#2426).

Skills are read in place from this repo's primary checkout, so a merge into its default branch
that touches `MACHINERY` waits while any drain or spec run on the box is alive. `reason` is the
one answer, read by `pr_settle.py --merge` (the lane) and `drain/drain.py`, which both turn it
into their exit-75 deferral.

What counts as alive:
- a drain: a process holding the lock on its `drain_mark` file under `DRAIN_DIR`, so a killed
  drain stops counting by dying;
- a spec run: a herdr agent that is not `done` and is either named `<repo>-spec-<n>` (the name
  `implement-dispatch --spec` gives it) or is the controller of a run file with a clump neither
  landed nor closed. `done` is the only finished state, as for the dispatch cap: a spec run sits
  `idle` while its slices build.

What never holds: the merging session's own spec run, the spec panes a merging drain started
itself (`own`), and the drain that started the merging spec run, which waits on it.

An answer that cannot be read (herdr, `gh`, a run file) holds the merge, never passes it.
"""

import contextlib
import fcntl
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(ROOT / "implement-spec"))
import runfile
import shellcmd
import tracker as issue_tracker

MACHINERY = ("implement/", "implement-spec/", "drain/", "flow/lane/")
DRAIN_DIR = "~/.cache/drain/alive"
SPEC_NAME = re.compile(r".+-spec-[0-9]+")


class Unknown(Exception):
    """Something `reason` has to read did not answer."""


def machinery_repo():
    """`owner/name` of the repo this file is read from; `RUN_HOLD_REPO` names it in a test."""
    return os.environ.get("RUN_HOLD_REPO") or shellcmd.origin_slug(str(ROOT))


def default_name():
    """The default branch of the checkout this file is read from."""
    return shellcmd.default_branch(str(ROOT)).split("/", 1)[1]


_mark = None  # this process's `Mark`, when it is a drain


def own(name):
    """Record that the running drain started the spec agent `name`; nothing outside a drain."""
    if _mark:
        _mark.own(name)


class Mark:
    """A live drain's lock file: the spec agents it started, readable by every merge."""

    def __init__(self, file):
        self.file, self.names = file, []

    def own(self, name):
        if name not in self.names:
            self.names.append(name)
            self.file.seek(0)
            self.file.truncate()
            json.dump(self.names, self.file)
            self.file.flush()


def _drain_dir():
    return Path(DRAIN_DIR).expanduser()


@contextlib.contextmanager
def drain_mark(pid=None):
    """Held by `drain.py` for as long as it runs; yields its `Mark`."""
    global _mark
    path = _drain_dir() / f"{pid or os.getpid()}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        _mark = Mark(file)
        try:
            yield _mark
        finally:
            _mark = None
            path.unlink(missing_ok=True)


def _live_drains():
    """`{pid: names it owns}` for every drain mark somebody holds locked."""
    live = {}
    try:
        paths = list(_drain_dir().iterdir())
    except FileNotFoundError:
        return live
    for path in paths:
        try:
            with path.open() as file:
                try:
                    fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    try:
                        names = json.loads(file.read() or "[]")
                    except ValueError:
                        names = []  # caught mid-write: it still holds, only owns nothing
                    live[path.stem] = names
        except FileNotFoundError:
            continue  # its drain ended between the listing and the look
    return live


def _agents():
    """`[(name, status, session id)]` of every named herdr agent."""
    out = shellcmd.herdr(["agent", "list"]).stdout
    return [
        (a["name"], a["agent_status"], (a.get("agent_session") or {}).get("value"))
        for a in json.loads(out)["result"]["agents"]
        if a.get("name")
    ]


def _run_controllers():
    """The controller names of the run files that still have a clump to finish."""
    root = Path(runfile.cache_root(runfile.env_root()))
    try:
        paths = [p for p in root.iterdir() if p.suffix == ".json"]
    except FileNotFoundError:
        return set()
    found = set()
    for path in paths:
        try:
            run = json.loads(path.read_text())
            if any(not runfile.settled(c) for c in run["clumps"]):
                found.add(run["controller"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Unknown(f"run file {path} is unreadable ({exc!r})") from exc
    return found


def live_runs():
    """What is alive and holds a merge by this process, one short phrase each."""
    agents = _agents()
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    mine = {name for name, _, sid in agents if session and sid == session}
    drains = _live_drains()
    started = set(drains.pop(str(os.getpid()), []))
    found = [
        f"drain (pid {pid})"
        for pid, names in sorted(drains.items())
        if not mine.intersection(names)
    ]
    controllers = _run_controllers()
    found += [
        f"spec run (agent {name})"
        for name, status, _ in agents
        if status != "done"
        and name not in mine
        and name not in started
        and (SPEC_NAME.fullmatch(name) or name in controllers)
    ]
    return found


def reason(pr, repo, tracker=None):
    """Why PR `pr` of `repo` must not be merged now, one line, or None."""
    try:
        ours = machinery_repo()
        if ours is None or repo.casefold() != ours.casefold():
            return None
        tracker = tracker or issue_tracker.GhTracker(repo)
        if tracker.pr_view(pr, "baseRefName")["baseRefName"] != default_name():
            return None  # a slice into `spec-<n>` changes nothing read in place
        touched = sorted(
            path
            for f in tracker.pr_files(pr)
            for path in (f["filename"], f.get("previous_filename"))
            if path and path.startswith(MACHINERY)
        )
        if not touched:
            return None
        alive = live_runs()
    except (
        Unknown,
        shellcmd.CmdError,
        issue_tracker.TrackerError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        why = " ".join(str(exc).split())[:150]
        return f"cannot tell whether a run is alive under this machinery merge: {why}"
    if not alive:
        return None
    return f"machinery merge ({touched[0]}) waits on {', '.join(alive)}"
