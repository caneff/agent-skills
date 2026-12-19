"""Whether a merge must wait because it would change scripts under a live run (#2426).

Skills are read in place from this repo's primary checkout, so a merge into its default branch
that touches `MACHINERY` waits while any drain or spec run on the box is alive. `reason` is the
one answer, read by `pr_settle.py --merge` (the lane) and drain (`drain/drain_merge.py` before
the seam, `drain/drain_work.py` at the merge), which both turn it into their exit-75 deferral.

What counts as alive:
- a drain: a process holding the lock on its `drain_mark` file under `DRAIN_DIR`, so a killed
  drain stops counting by dying;
- a spec run: a herdr agent that is not `done` and is either named `<repo>-spec-<n>` (the name
  `implement-dispatch --spec` gives it) or is the controller of a run file with a clump neither
  landed nor closed. `done` is the only finished state, as for the dispatch cap: a spec run sits
  `idle` while its slices build.

What never holds: the merging session's own spec run, a merging drain's own lock, and the drain
that handed the merging session its spec run (`own`: drain's host session), which waits on it.

An answer that cannot be read (herdr, `gh`, a run file) holds the merge, never passes it.
"""

import contextlib
import fcntl
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(ROOT / "implement-spec"))
import runfile
import shellcmd
import tracker as issue_tracker
import tracker_core

MACHINERY = ("implement/", "implement-spec/", "drain/", "flow/lane/")
DRAIN_DIR = "~/.cache/drain/alive"
SPEC_NAME = re.compile(r".+-spec-([0-9]+)")
RUN_FILE_HOURS = 48  # past a spec run's 12 h clock: an abandoned run stops holding


class Unknown(Exception):
    """Something `reason` has to read did not answer."""


class Tracker(issue_tracker.GhTracker):
    """`GhTracker` and the one read only this check makes. It lives here, not in
    `common/tracker.py`, because that file is over the file-size cap and owed a split
    (`tests/file-size-exceptions.txt`), so it may not grow."""

    def pr_files(self, pr):
        """The files PR `pr` changes, every page, as REST objects (`filename` and, on a
        rename, `previous_filename`)."""
        files = self._pages(self._path(f"pulls/{int(pr)}/files?per_page=100"), "files")
        if not all(isinstance(f, dict) and "filename" in f for f in files):
            raise tracker_core.TrackerError(
                f"PR #{pr}: a changed file came back malformed"
            )
        return files


def machinery_repo():
    """`owner/name` of the repo this file is read from; `RUN_HOLD_REPO` names it in a test."""
    return os.environ.get("RUN_HOLD_REPO") or shellcmd.origin_slug(str(ROOT))


def default_name():
    """The default branch of the checkout this file is read from."""
    return shellcmd.default_branch(str(ROOT)).split("/", 1)[1]


_mark = None  # this process's lock file, when it is a drain


def own(name):
    """Record that the running drain started the spec agent `name`; nothing outside a drain."""
    if _mark:
        print(name, file=_mark, flush=True)


def _drain_dir():
    return Path(DRAIN_DIR).expanduser()


@contextlib.contextmanager
def drain_mark(pid=None):
    """Held by `drain.py` for as long as it runs."""
    global _mark
    path = _drain_dir() / f"{pid or os.getpid()}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        _mark = file
        try:
            yield
        finally:
            _mark = None
            path.unlink(missing_ok=True)


def _live_drains():
    """`{pid: names it started}` for every drain mark somebody holds locked."""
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
                    live[path.stem] = file.read().split()
        except FileNotFoundError:
            continue  # its drain ended between the listing and the look
    return live


def _agents():
    """The herdr record of every named agent."""
    out = shellcmd.herdr(["agent", "list"]).stdout
    return [a for a in json.loads(out)["result"]["agents"] if a.get("name")]


def _run_controllers():
    """The controller names of the recent run files that still have a clump to finish."""
    root = Path(runfile.cache_root(runfile.env_root()))
    try:
        paths = [p for p in root.iterdir() if p.suffix == ".json"]
    except FileNotFoundError:
        return set()
    found = set()
    oldest = time.time() - RUN_FILE_HOURS * 3600
    for path in paths:
        if not Path(f"{path}.lock").exists() or path.stat().st_mtime < oldest:
            continue
        try:
            run = json.loads(path.read_text())
            if any(not runfile.settled(c) for c in run["clumps"]):
                found.add(run["controller"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Unknown(f"run file {path} is unreadable ({exc!r})") from exc
    return found


def _awaits_merge(agent, tracker):
    """Whether `agent` is a spec run of this checkout with nothing left but its merge."""
    name = SPEC_NAME.fullmatch(agent["name"])
    if not name or agent["agent_status"] != "idle":
        return False
    branch = f"spec-{name[1]}"
    here = ROOT / ".claude" / "worktrees" / branch
    return Path(agent.get("cwd") or "") == here and bool(tracker.open_prs(branch))


def live_runs(tracker):
    """What is alive and holds a merge by this process, one short phrase each. `tracker` is
    this repo's."""
    agents = _agents()
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    mine = {
        a["name"]
        for a in agents
        if session and (a.get("agent_session") or {}).get("value") == session
    }
    drains = _live_drains()
    drains.pop(str(os.getpid()), None)
    found = [
        f"drain (pid {pid})"
        for pid, names in sorted(drains.items())
        if not mine.intersection(names)
    ]
    controllers = _run_controllers()
    found += [
        f"spec run (agent {a['name']})"
        for a in agents
        if a["agent_status"] != "done"
        and a["name"] not in mine
        and (SPEC_NAME.fullmatch(a["name"]) or a["name"] in controllers)
        and not _awaits_merge(a, tracker)
    ]
    return found


def reason(pr, repo, tracker=None):
    """Why PR `pr` of `repo` must not be merged now, one line, or None. `tracker` is
    `repo`'s and answers `pr_files` (`Tracker`, or the in-memory one in a test)."""
    try:
        ours = machinery_repo()
        if ours is None or repo.casefold() != ours.casefold():
            return None
        tracker = tracker or Tracker(repo)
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
        alive = live_runs(tracker)
    except (
        Unknown,
        shellcmd.CmdError,
        tracker_core.TrackerError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        why = " ".join(f"{type(exc).__name__}: {exc}".split())[:200]
        return f"cannot tell whether this merge must wait on a run: {why}"
    if not alive:
        return None
    return f"machinery merge ({touched[0]}) waits on {', '.join(alive)}"
