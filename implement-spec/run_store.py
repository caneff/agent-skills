"""Where a run file lives and how it is read and replaced: the cache root, the
path, the lock, `load`, `save`, and the target repo it names."""

import contextlib
import fcntl
import json
import math
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
from run_schema import RunFileError, validate_run

CACHE_DIR = "~/.cache/spec-run"


# How long a writer waits for the run file's lock before refusing, matching the
# `flock -w 30` the dispatch lane already waits with.
LOCK_TIMEOUT = 30.0


# A run id becomes a filename, so it is letters, digits, dash, dot and
# underscore, starting with a letter or a digit: a `/` or a `..` would write
# the run's state outside the cache dir, and a leading dot hides it from the
# reader coming back after a restart. `\Z` and not `$`, which also matches
# before a trailing newline — a run id with a newline in it is a filename with
# a newline in it.
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


def checkout_top(where):
    """The absolute path of the **primary checkout** of the repo `where` is
    in — `where` a checkout root, a linked worktree, or any directory inside
    either, a trailing slash included — or a `RunFileError` when `where` is
    not in a git checkout. Comparing primary checkouts, not spellings, is
    what makes a subdirectory, `path/` or a linked worktree the same target.
    A blank `where` is refused: `git -C ""` stays in the cwd, so an unset shell
    variable would record whatever repo the controller stands in."""
    if not isinstance(where, str) or not where.strip():
        raise RunFileError("no checkout named: the path is blank")
    try:
        done = shellcmd.git(
            ["-C", str(Path(where).expanduser()), "worktree", "list", "--porcelain"],
            timeout=30,
        )
    except shellcmd.CmdError as exc:
        raise RunFileError(f"{where} is not a git checkout: {exc}") from None
    first = done.stdout.split("\n", 1)[0]
    if not first.startswith("worktree "):
        raise RunFileError(
            f"{where} is not a git checkout: git worktree list named no worktree"
        )
    return str(Path(first[len("worktree ") :]).resolve())


def target_repo(run):
    """The checkout a run targets, or a `RunFileError` when its run file names
    none. A run file from before the field loads (as `job` does), so the
    refusal is here, at each reader that needs the answer: a missing target
    read as "no check needed" is a `--repo`-less command aimed at whatever
    repo the cwd happens to be."""
    if run.get("repo") is None:
        raise RunFileError(
            f"run {run['run_id']} names no target repo — it was started "
            "before `runfile.py start --repo`; start a new run"
        )
    return run["repo"]


def env_number(name, default):
    """A non-negative, finite number from the environment, or `default` when
    the variable is unset or empty (`VAR=` is the shell's way to clear an
    override). Every environment read in this module goes through here: an
    unguarded `float()` turns a value inherited from a parent shell into a
    traceback, and the one moment these are read is a controller recovering
    from a restart, which needs the diagnostic. `inf` parses and would wait
    forever; `nan` parses and compares false against every deadline, which is
    the same wait with no name."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise RunFileError(f"{name} is not a number: {raw!r}") from None
    if not math.isfinite(value) or value < 0:
        raise RunFileError(f"{name} is not a non-negative, finite number: {raw!r}")
    return value


def checked_run_id(run_id):
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id) or ".." in run_id:
        raise RunFileError(f"not a run id: {run_id!r}")
    return run_id


def cache_root(root=None):
    return root or str(Path(CACHE_DIR).expanduser())


def env_root():
    """The root a CLI passes down: `SPEC_RUN_CACHE_DIR`, `~` expanded, or
    None for the default. Every run CLI resolves the environment here
    once and hands the result to in-process calls as `root`."""
    override = os.environ.get("SPEC_RUN_CACHE_DIR")
    return str(Path(override).expanduser()) if override else None


def path(run_id, root=None):
    return str(Path(cache_root(root)) / f"{checked_run_id(run_id)}.json")


@contextlib.contextmanager
def locked(run_id, root=None):
    """Hold the run file's advisory lock across a read-modify-replace. Without
    it two commands racing both read, both replace, and the second writes back
    a run that never saw the first — a landing's sha overwritten by a stale
    `landed: null`, and a resumed controller re-dispatching work that already
    landed. `flock`, the same lock the dispatch lane waits on.

    The lock lives beside the run file as `<run-id>.json.lock`, because the run
    file itself does not exist yet when `start` takes the lock."""
    lock_path = path(run_id, root) + ".lock"
    timeout = env_number("SPEC_RUN_RUNFILE_LOCK_TIMEOUT", LOCK_TIMEOUT)
    try:
        Path(lock_path).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise RunFileError(f"could not open the lock {lock_path}: {exc}") from exc
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RunFileError(
                        f"timed out after {timeout:g}s waiting for the lock "
                        f"{lock_path} — another writer is holding it"
                    ) from None
                time.sleep(0.05)
        # Only ever set by a test, to hold this critical section open past
        # another writer's read: nothing else can witness the lock rather than
        # pass on how two processes happen to interleave.
        delay = env_number("SPEC_RUN_RUNFILE_DELAY_MS", 0)
        if delay:
            time.sleep(delay / 1000)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def save(run, root=None):
    """Replace the run file in one step. The machine going down mid-write is
    the event this file exists to survive, and a half-written run file reads
    as a run with no clumps — so the new state is written beside the old one,
    flushed to disk, and moved over it with `os.replace`. A reader sees the
    old file or the new one, never a torn one."""
    target = path(run["run_id"], root)
    directory = Path(target).parent
    tmp = f"{target}.tmp.{os.getpid()}"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with Path(tmp).open("w") as fh:
            json.dump(run, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        Path(tmp).replace(target)
    except OSError as exc:
        raise RunFileError(f"could not write {target}: {exc}") from exc
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()
    fsync_dir(directory)


def fsync_dir(directory):
    """Make the rename itself durable, best effort. The file is already
    written and moved by the time this runs, so nothing here may raise: a
    directory that cannot be opened or synced (mode 0300, a filesystem that
    refuses it) must not report a write that landed as a write that failed —
    the caller would retry and meet "already has a file"."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def load(run_id, root=None):
    """The run file of `run_id` as a dict, validated field by field. Raises
    `RunFileError` when the file is missing, not JSON, not a run, or names a
    different run: a run file the code does not recognise is refused, never
    read as an empty run."""
    target = path(run_id, root)
    try:
        with Path(target).open() as fh:
            run = json.load(fh)
    except OSError as exc:
        raise RunFileError(f"no run file at {target}: {exc.strerror}") from exc
    except ValueError as exc:
        raise RunFileError(f"{target} is not readable JSON: {exc}") from exc
    validate_run(run, run_id, target)
    return run


def run_files(root=None):
    """Every run file in the cache, as `(path, run, error)`: `run` validated
    by `load` and `error` None, or `run` None and `error` the `RunFileError`
    that refused it. This is the one test for "is this a run file" (#2583): a
    `*.json` that holds a JSON object with a `run_id`. The cache also keeps
    other tools' JSON (a candidates list), which is no run and is passed over;
    a file that is not JSON at all, or claims to be a run and fails to load,
    is yielded with its error, never skipped, since a skipped run file reads
    as a worker that is not there. A cache that does not exist holds none; one
    that cannot be listed raises."""
    base = Path(cache_root(root))
    try:
        files = sorted(base.glob("*.json")) if base.is_dir() else []
    except OSError as exc:
        raise RunFileError(f"could not list the run files in {base}: {exc}") from exc
    for file in files:
        try:
            data = json.loads(file.read_text())
        except (OSError, ValueError) as exc:
            yield file, None, RunFileError(f"could not read {file}: {exc}")
            continue
        if not (isinstance(data, dict) and "run_id" in data):
            continue
        try:
            checked_run_id(file.stem)
            validate_run(data, file.stem, file)
            yield file, data, None
        except RunFileError as exc:
            yield file, None, exc


def clumps_of(agent_id, root=None):
    """`(run, clump)` for every clump `agent_id` works. Raises when none is
    found and a run file could not be read, since the clump may be in that
    one."""
    found, unread = [], None
    for _, run, error in run_files(root):
        if error is not None:
            unread = error
            continue
        found += [(run, c) for c in run["clumps"] if c["agent"] == agent_id]
    if not found and unread:
        raise unread
    return found
