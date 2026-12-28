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


# Matches the `flock -w 30` the dispatch lane waits with.
LOCK_TIMEOUT = 30.0


# A run id becomes a filename: a `/` or `..` would write state outside the cache
# dir, and a leading dot hides it from the reader coming back after a restart.
# `\Z`, not `$`, which also matches before a trailing newline.
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


def checkout_top(where):
    """The absolute path of the **primary checkout** of the repo `where` is in, so a
    subdirectory, `path/` and a linked worktree are the same target; `RunFileError`
    when `where` is in no git checkout. A blank `where` is refused: `git -C ""`
    stays in the cwd, so an unset shell variable would record the controller's own
    repo."""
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
    none. A file from before the field still loads, so each reader that needs
    the answer refuses here: a missing target read as "no check needed" aims a
    `--repo`-less command at the cwd's repo."""
    if run.get("repo") is None:
        raise RunFileError(
            f"run {run['run_id']} names no target repo — it was started "
            "before `runfile.py start --repo`; start a new run"
        )
    return run["repo"]


def env_number(name, default):
    """A non-negative, finite number from the environment, or `default` when the
    variable is unset or empty. A bad inherited value is a diagnostic, not a
    traceback; `inf` would wait forever and `nan` compares false against every
    deadline."""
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
    """`root` when a test passes one, else `SPEC_RUN_CACHE_DIR`, else the default."""
    return root or env_root() or str(Path(CACHE_DIR).expanduser())


def env_root():
    """`SPEC_RUN_CACHE_DIR`, `~` expanded, or None for the default."""
    override = os.environ.get("SPEC_RUN_CACHE_DIR")
    return str(Path(override).expanduser()) if override else None


def path(run_id, root=None):
    return str(Path(cache_root(root)) / f"{checked_run_id(run_id)}.json")


@contextlib.contextmanager
def locked(run_id, root=None):
    """Hold the run file's advisory lock across a read-modify-replace, so a second
    writer cannot write back a run that never saw the first.

    The lock is its own file, `<run-id>.json.lock`, because the run file does
    not exist yet when `start` takes the lock."""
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
    """Replace the run file in one step: a half-written file reads as a run with
    no clumps, so the new state is written beside the old one, flushed, and
    moved over it with `os.replace`. A reader sees the old file or the new one,
    never a torn one."""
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
    """Make the rename durable, best effort. The file is already written and
    moved, so nothing here may raise: reporting a landed write as failed makes
    the caller retry and meet "already has a file"."""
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
    """The run file of `run_id` as a validated dict. Raises `RunFileError` when the
    file is missing, not JSON, not a run, or names a different run: never read as
    an empty run."""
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
    """Every run file in the cache, as `(path, run, None)` or `(path, None, error)`.
    A run file is a `*.json` holding a JSON object with a `run_id`; other tools'
    JSON is passed over. A file that is not JSON, or claims to be a run and fails
    to load, is yielded with its error: skipped, it reads as a worker that is not
    there. A missing cache holds none; one that cannot be listed raises."""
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
