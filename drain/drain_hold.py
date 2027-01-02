"""The hold `drain --stop` leaves, so that nothing restarts the drain it ended (#3246): one file
per held repo under `HOLD_DIR`, `all.json` for every repo. A repo is its origin's `owner/name`,
and `None` is every repo. A hold file that is there but cannot be read counts as a hold.
"""

import json
import os
import shlex
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path

import drain_shell
import run_hold
from scratch_run import one_line

HOLD_DIR = "~/.cache/drain/holds"


def _dir():
    return Path(HOLD_DIR).expanduser()


def _path(repo):
    return _dir() / f"{repo.casefold().replace('/', '__') if repo else 'all'}.json"


def _read(path):
    """What the hold file at `path` says, one line, or None when there is none."""
    try:
        hold = json.loads(path.read_text())
        return f"held since {hold['at']}: {hold['reason']}"
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"held: {path} cannot be read ({type(exc).__name__}), which counts as a hold"


def held(repo, root=None):
    """Every hold on `repo`, one line; None when it is not held. With `root`, the repo's primary
    checkout, each names the command that lifts it."""
    found = []
    for scope, lift in ((repo, "--repo"), (None, "--all")):
        what = _read(_path(scope))
        if what:
            if root:
                if scope:
                    lift = f"{lift} {shlex.quote(root)}"
                what += f" (lift it with `drain --resume {lift}`)"
            found.append(what)
    return "; ".join(found) or None


def legacy_twin(repo, backend):
    """A line naming a live drain on `repo` whose mark records no backend, else None: it may be
    `backend`'s, and what it owns cannot be told, so this one yields."""
    for pid, theirs in sorted(
        run_hold.live_on(repo, backend, exclude=os.getpid()).items()
    ):
        if not theirs:
            return (
                f"a live drain (pid {pid}) on {repo} records no backend, so it may be "
                f"--backend {backend}'s; `drain --stop --repo` ends it"
            )
    return None


def guarded(repo, root, run, backend):
    """`run()` under drain's mark, and its exit code. A held `repo` is refused first, and so is a
    second drain of the same `backend` on it (`run_hold.drain_slot`, taken before anything is
    read). The mark is taken before the hold is read, and `--stop` writes the hold before it
    reads the marks, so a drain starting during a stop is either refused or signalled. A SIGTERM
    under a hold, from the moment the mark is taken, ends on a line with the hold's time and
    reason."""
    try:
        # a machinery merge elsewhere waits on it
        with (
            run_hold.drain_mark(repo=repo, backend=backend),
            run_hold.drain_slot(repo, backend) as holder,
        ):
            why = (
                held(repo, root)
                or (
                    holder
                    and f"a drain of --backend {backend} is already live on {repo} (pid {holder})"
                )
                or legacy_twin(repo, backend)
            )
            if why:
                print(f"drain.py: {why}", file=sys.stderr)
                return 1
            return run()
    except SystemExit:
        why = held(repo)
        if why:
            drain_shell.say(f"stopped: {why}")
        raise


def command(args, repo, root):
    """`--stop` or `--resume` on `repo`, or on every repo when it is None; the exit code."""
    try:
        if args.stop:
            return _stop(repo, " ".join(args.reason.split()))
        return _resume(repo, root)
    except OSError as exc:
        print(f"drain.py: {one_line(exc)}", file=sys.stderr)
        return 1


def _stop(repo, reason):
    """Write the hold, then SIGTERM the live drains it covers; 1 when one that it may cover
    was not signalled."""
    path = _path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    new = path.with_suffix(f".{os.getpid()}.tmp")
    new.write_text(json.dumps({"at": at, "reason": reason}))
    new.replace(path)  # a drain never reads half a hold
    said, missed, signalled = [], [], False
    for pid, theirs in sorted(run_hold.live_drains().items()):
        if repo and not theirs:
            missed.append(
                f"drain.py: a live drain (pid {pid}) records no repo, so it was not "
                "signalled; if it is this repo's, `drain --stop --all` ends it"
            )
        elif not repo or theirs.casefold() == repo.casefold():
            try:
                os.kill(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                continue  # it ended by itself
            signalled = True
            said.append(f"sent SIGTERM to drain (pid {pid})")
    # said after every signal: a print that fails (a closed pipe) must leave no drain running
    drain_shell.say(f"held {repo or 'every repo'}: {reason}")
    for line in missed:
        print(line, file=sys.stderr)
    if not (signalled or missed):
        said.append("no live drain to signal")
    for line in said:
        drain_shell.say(line)
    return 1 if missed else 0


def _resume(repo, root):
    """Remove the hold and start nothing; say what still holds."""
    path, name = _path(repo), repo or "every repo"
    try:
        path.unlink()
        drain_shell.say(f"lifted the hold on {name}; nothing was started")
    except FileNotFoundError:
        drain_shell.say(f"no hold on {name} to lift; nothing was started")
    if repo:
        why = held(repo, root)
        if why:
            drain_shell.say(f"still {why}")
    else:
        for left in sorted(_dir().glob("*.json")):
            drain_shell.say(
                f"still held: {left.stem.replace('__', '/', 1)} (its own `drain --resume`)"
            )
    return 0
