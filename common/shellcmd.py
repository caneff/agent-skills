"""The one way a Python script asks git, GitHub or herdr a question (#1778, spec #1730).

Every call has an `ok=` exit contract (an exit outside it raises `CmdError`, so a tool that failed
outright is never read as the answer an exit 1 can be), a timeout, and an environment with the
git-redirecting variables removed (#625): a leaked `GIT_DIR` would otherwise point every `git -C`
call at another repo. The directory belongs to no skill; callers wrap `CmdError` in their own
exception type at their edge."""

import contextlib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
from pathlib import Path

TIMEOUT = (
    120  # seconds; every call is bounded, a hung tool is an error and never a wait
)

# Git reads these ahead of any `-C` or path argument (#625).
# Mirrored in flow/lane/src/runner.rs GIT_REDIRECT_VARS; change both together.
GIT_REDIRECT_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


class CmdError(Exception):
    """A command exited outside `ok=`, timed out, or was not found; str() is `<cmd>: <why>`."""


def scrubbed_env():
    """The current environment minus the git-redirecting variables."""
    return {k: v for k, v in os.environ.items() if k not in GIT_REDIRECT_VARS}


def _run(cmd, ok, cwd, timeout):
    try:
        # errors="replace": non-UTF-8 output still counts lines (#1979).
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            cwd=cwd,
            env=scrubbed_env(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise CmdError(f"{' '.join(cmd)}: timed out after {timeout}s") from None
    except OSError as e:
        raise CmdError(f"{' '.join(cmd)}: {e}") from None
    if ok is not None and r.returncode not in ok:
        raise CmdError(f"{' '.join(cmd)}: {r.stderr.strip() or f'exit {r.returncode}'}")
    return r


def run(cmd, ok=(0,), cwd=None, timeout=TIMEOUT):
    """Any other command, with the same contract as `git`. `ok=None` hands back every exit
    status for the caller to judge (one that never ran is still a CmdError), and `timeout=None`
    is for a command that bounds its own wait."""
    return _run(list(cmd), ok, cwd, timeout)


def stream(cmd):
    """`(exit status, output)` of `cmd`, stderr with stdout, each line passed through as it
    comes. A TERM to this process reaches `cmd`, which may have a tree to remove. Main thread."""
    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        env=scrubbed_env(),
    ) as proc:
        previous = signal.signal(signal.SIGTERM, lambda *_: proc.terminate())
        seen = []
        try:
            for line in proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
                seen.append(line)
        finally:
            signal.signal(signal.SIGTERM, previous)
    return proc.returncode, "".join(seen)


def git(args, ok=(0,), cwd=None, timeout=TIMEOUT):
    """`git <args>`'s CompletedProcess, raising CmdError on an exit not in `ok`. A query whose exit 1
    is an answer (`rev-parse --verify --quiet`, `merge-base --is-ancestor`) passes `ok=(0, 1)`."""
    return _run(["git", *args], ok, cwd, timeout)


def gh(args, ok=(0,), cwd=None, timeout=TIMEOUT):
    """`gh <args>`'s CompletedProcess, with the same contract as `git`."""
    return _run(["gh", *args], ok, cwd, timeout)


def herdr(args, ok=(0,), cwd=None, timeout=TIMEOUT):
    """`herdr <args>`'s CompletedProcess, with the same contract as `git` and `gh`."""
    return _run(["herdr", *args], ok, cwd, timeout)


def herdr_agent(name, timeout=TIMEOUT):
    """The herdr record of agent `name` (`agent_status`, `pane_id`, ...), or None when herdr has no
    such agent. Any other failure, a timeout included, raises CmdError: a herdr that cannot be
    asked is not a worker that is gone."""
    cmd = ["herdr", "agent", "get", name]
    r = _run(cmd, (0, 1, 2), None, timeout)
    body = {}
    for text in (r.stdout, r.stderr):  # a result prints on stdout, an error on stderr
        with contextlib.suppress(ValueError):
            body = json.loads(text)
            break
    result = body.get("result") if isinstance(body, dict) else None
    if r.returncode == 0 and isinstance(result, dict):
        # `{"result": {"agent": {...}}}`; in the flat `{"result": {"agent_status": ...}}` shape
        # `agent` is absent or the agent kind (`"claude"`), and the result is the record.
        record = result.get("agent")
        return record if isinstance(record, dict) else result
    if (
        isinstance(body, dict)
        and (body.get("error") or {}).get("code") == "agent_not_found"
    ):
        return None
    raise CmdError(
        f"{' '.join(cmd)}: {(r.stderr or r.stdout).strip()[:150] or f'exit {r.returncode}'}"
    )


_WORKTREE_LOCK = (
    threading.Lock()
)  # `git worktree add` and `prune` are not safe to run at once


@contextlib.contextmanager
def scratch_worktree(repo, rev, path):
    """Yield `path`, a detached worktree of `repo` at `rev`; remove and prune it on every exit,
    an exception included. Raises CmdError when the add fails, and when `path` is still there
    after the remove: git exits 128 both for a tree already gone and for one it could not remove
    (locked, a failed delete), so only the path tells them apart. The body's own exception wins
    over a leftover, which is then printed on stderr."""
    with _WORKTREE_LOCK:
        git(["-C", repo, "worktree", "add", "--detach", path, rev])
    body_raised = True
    try:
        yield path
        body_raised = False
    finally:
        with _WORKTREE_LOCK:
            r = git(["-C", repo, "worktree", "remove", "--force", path], ok=(0, 128))
            git(["-C", repo, "worktree", "prune"], ok=(0, 128))
        if os.path.lexists(path):
            left = (
                f"git worktree remove --force {path}: {r.stderr.strip() or f'exit {r.returncode}'}; "
                f"remove {path} by hand"
            )
            if not body_raised:
                raise CmdError(left)
            # Printed, since a note on the body's exception would not show in its str().
            print(f"scratch_worktree: {left}", file=sys.stderr)


def ensure_ignored(directory, path, rule):
    """Leave `path` (relative to `directory`, in a git workspace) git-ignored, adding `rule` to the
    local `info/exclude` when none covers it, so no tracked file changes. Raises RuntimeError, with
    that file as it was, when the rule does not take."""

    def ignored():
        r = git(["check-ignore", "-q", path], ok=(0, 1), cwd=directory)
        return r.returncode == 0

    if ignored():
        return
    named = git(["rev-parse", "--git-path", "info/exclude"], cwd=directory)
    # an absolute answer (a linked worktree) stands alone
    exclude = Path(directory, named.stdout.strip())
    exclude.parent.mkdir(parents=True, exist_ok=True)
    # Every worktree of the repo shares the file, so callers take turns and only ever append.
    with exclude.open("ab+") as shared:
        fcntl.flock(shared, fcntl.LOCK_EX)
        if ignored():
            return
        size = shared.seek(0, os.SEEK_END)
        shared.seek(max(size - 1, 0))
        gap = b"" if shared.read() in (b"", b"\n") else b"\n"
        shared.write(gap + rule.encode() + b"\n")
        shared.flush()
        if not ignored():
            shared.truncate(size)
            raise RuntimeError(
                f"{Path(directory, path)} is not ignored, even with {rule} in info/exclude: "
                "a .gitignore rule re-includes it"
            )


def default_branch(repo):
    """`origin/<default>` as `repo` records it. Refuses, never guesses `main`, when `origin/HEAD`
    is unset, naming the `git remote set-head` that records it."""
    r = git(
        ["-C", repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
        ok=(0, 1),
    )
    if (
        r.returncode == 1
    ):  # `--quiet` makes exit 1 mean exactly "not set"; any other failure raised above
        raise CmdError(
            f"{repo} has no `origin/HEAD`, so no recorded default branch, and it will not be "
            "assumed to be `main`: record it with `git remote set-head origin -a`"
        )
    return r.stdout.strip()


_SLUG = re.compile(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$")


def origin_slug(repo):
    """`owner/name` of `repo`'s origin, or None when origin is not a github.com remote. A name
    with dots in it (`a.b`) keeps them; only a trailing `.git` is dropped. A repo with no origin
    raises CmdError, so it is never reported as one whose origin is elsewhere."""
    url = git(["-C", repo, "remote", "get-url", "origin"]).stdout.strip()
    return url_slug(url)


def url_slug(url):
    """`owner/name` of a github.com remote URL, or None."""
    m = _SLUG.search(url)
    return m.group(1) if m else None
