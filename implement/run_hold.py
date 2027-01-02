"""Whether a merge must wait because it would change scripts under a live drain.

Skills are read in place from this repo's primary checkout, so a merge into its
default branch that touches `MACHINERY` waits while any other drain on the box is
alive. `reason` is the one answer; `pr_settle.py --merge` and drain turn it into
their exit-75 deferral.

A drain is alive while a process holds the lock on its `drain_mark` file under
`DRAIN_DIR`, so a killed drain stops counting by dying. A merging drain's own lock
never holds it.

An answer that cannot be read holds the merge, never passes it.
"""

import contextlib
import fcntl
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import shellcmd
import tracker as issue_tracker
import tracker_core

MACHINERY = ("implement/", "implement-spec/", "drain/", "flow/lane/")
DRAIN_DIR = "~/.cache/drain/alive"


class Tracker(issue_tracker.GhTracker):
    """`GhTracker` and two reads of its own: this check's, and drain's of a spec's slices."""

    def pr_files(self, pr):
        """The files PR `pr` changes, every page, as REST objects (`filename` and, on a
        rename, `previous_filename`)."""
        files = self._pages(self._path(f"pulls/{int(pr)}/files?per_page=100"), "files")
        if not all(isinstance(f, dict) and "filename" in f for f in files):
            raise tracker_core.TrackerError(
                f"PR #{pr}: a changed file came back malformed"
            )
        return files

    def sub_issues(self, number):
        """Issue `number`'s sub-issues, every page, as REST objects."""
        return self._pages(
            self._path(f"issues/{int(number)}/sub_issues?per_page=100"), "issues"
        )


def machinery_repo():
    """`owner/name` of the repo this file is read from; `RUN_HOLD_REPO` names it in a test."""
    return os.environ.get("RUN_HOLD_REPO") or shellcmd.origin_slug(str(ROOT))


def default_name():
    """The default branch of the checkout this file is read from."""
    return shellcmd.default_branch(str(ROOT)).split("/", 1)[1]


def _drain_dir():
    return Path(DRAIN_DIR).expanduser()


@contextlib.contextmanager
def drain_mark(pid=None, repo="", backend=""):
    """Held by `drain.py` for as long as it runs, on `repo`, under `backend` (line 2)."""
    path = _drain_dir() / f"{pid or os.getpid()}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as file:
        # before the lock: a mark seen locked already names its repo and backend
        file.write(f"{repo}\n{backend}")
        file.flush()
        fcntl.flock(file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            path.unlink(missing_ok=True)


@contextlib.contextmanager
def drain_slot(repo, backend):
    """Yields `None` once this process holds the one slot of `backend` on `repo`, else the pid of
    the drain that holds it (or "?" when it wrote none). The lock is atomic, so of two drains
    started together exactly one gets it, and it goes when its process does."""
    path = (
        _drain_dir().parent
        / "slots"
        / f"{repo.casefold().replace('/', '__')}.{backend}.lock"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.seek(0)
            yield file.read().strip() or "?"
            return
        file.truncate(0)
        file.write(str(os.getpid()))
        file.flush()
        yield None


def live_marks():
    """`{pid: (repo, backend)}` of every drain whose mark somebody holds locked; either is ""
    on a mark that records none, and a mark with no backend counts as any backend's."""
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
                    repo, _, backend = file.read().partition("\n")
                    live[path.stem] = (repo.strip(), backend.strip())
        except FileNotFoundError:
            continue  # its drain ended between the listing and the look
    return live


def live_drains():
    """`{pid: repo}` of `live_marks`."""
    return {pid: repo for pid, (repo, _) in live_marks().items()}


def live_on(repo, backend, exclude=None):
    """`{pid: backend}` of the live drains on `repo` that `backend` names, bar pid `exclude`:
    those of that backend and those whose mark records none. `backend` None names every one."""
    return {
        pid: theirs
        for pid, (there, theirs) in live_marks().items()
        if pid != str(exclude)
        and there.casefold() == repo.casefold()
        and (backend is None or theirs in (backend, ""))
    }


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
        alive = set(live_drains()) - {str(os.getpid())}
    except (
        shellcmd.CmdError,
        tracker_core.TrackerError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        why = " ".join(f"{type(exc).__name__}: {exc}".split())[:200]
        return f"cannot tell whether this merge must wait on a drain: {why}"
    if not alive:
        return None
    drains = ", ".join(f"drain (pid {pid})" for pid in sorted(alive))
    return f"machinery merge ({touched[0]}) waits on {drains}"
