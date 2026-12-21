"""Run a long command, alone or in a throwaway worktree, under a wall clock (spec #1730).

The one copy of what drain's per-merge run and the nightly backstop's full run share: a command in
its own process group, so the wall clock, ctrl-C and SIGTERM reach everything it started, and a
detached scratch worktree of a revision (`shellcmd.scratch_worktree`) with every tracked
`package-lock.json` installed before the command. Every failure raises `ScratchError`; callers wrap
it in their own exception type at their edge. The directory belongs to no skill, so backstop uses
this without importing drain (#1779)."""

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import shellcmd


class ScratchError(Exception):
    """A run failed: it could not start, passed its wall clock, or exited non-zero. `code` is
    the command's own exit status when it ran and exited non-zero, else `None`."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def one_line(text, limit=300):
    """`text` with its whitespace collapsed, cut to `limit` characters."""
    return " ".join(str(text).split())[:limit]


def _kill(proc):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    if proc.stdout:
        proc.stdout.close()


# `run_group(..., lifeline=True)`: the group leader holds a read end whose
# write end only the caller has, and kills its own group when that closes, so
# a caller that is SIGKILLed (which reaches its group, not this one) still
# takes the command with it (#2240).
_LIFELINE = """exec 3<&0
(read _ <&3; kill -KILL 0) >/dev/null 2>&1 &
watch=$!
"$@" </dev/null 3<&-
status=$?
kill "$watch"
exit $status"""


def run_group(
    cmd,
    cwd,
    timeout,
    out=None,
    preexec=None,
    stderr=subprocess.STDOUT,
    lifeline=False,
):
    """`(exit code, output)` of `cmd` in its own process group, with the git-redirecting variables
    scrubbed. With `out` (an open file) the output goes there and `output` is ''. Past `timeout`
    seconds the whole group is killed and `ScratchError` raised; a command that cannot start raises
    `OSError`. `stderr` is where stderr goes, with the output by default. `lifeline` also kills the
    group when this process dies without unwinding; a command that cannot start then exits 127."""
    ends = os.pipe() if lifeline else ()
    try:
        proc = subprocess.Popen(
            ["sh", "-c", _LIFELINE, "sh", *cmd] if lifeline else cmd,
            cwd=cwd,
            stdin=ends[0] if ends else None,
            stdout=out or subprocess.PIPE,
            stderr=stderr,
            text=True,
            env=shellcmd.scrubbed_env(),
            start_new_session=True,
            preexec_fn=preexec,
        )
        try:
            text, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(proc)
            raise ScratchError(f"{cmd[0]} passed the {timeout}s wall clock") from None
        except BaseException:
            _kill(proc)
            raise
    finally:
        for end in ends:
            os.close(end)
    return proc.returncode, text or ""


def _json(path):
    """The JSON object in `path`, or None when there is none to read."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _installed(directory):
    """True when `directory`'s node_modules holds what its `package-lock.json` pins, by the record
    npm writes there last: every package it lists is the locked one and on disk, and only an
    optional package is absent. A `package-lock.json` of version 1 lists no `packages`, so the
    record's presence is the answer."""
    lock = _json(directory / "package-lock.json")
    record = _json(directory / "node_modules" / ".package-lock.json")
    if lock is None or record is None:
        return False
    if "packages" not in lock:
        return True
    locked, held = lock["packages"], record.get("packages", {})
    pin = ("version", "resolved", "integrity")
    return all(
        all(entry.get(k) == locked.get(name, {}).get(k) for k in pin)
        and (directory / name / "package.json").is_file()
        for name, entry in held.items()
    ) and all(
        name in held or entry.get("optional") for name, entry in locked.items() if name
    )


def _scripts(directory):
    return (_json(directory / "package.json") or {}).get("scripts") or {}


def _primary_twin(directory):
    """The primary checkout's copy of `directory`, when its install can serve `directory`, a folder
    of a linked worktree: the same `package.json` and `package-lock.json`. Else None. A package
    linked from the repo itself (a workspace) would resolve to the primary's source, and an install
    script may write outside node_modules, so a folder with either is not served."""
    prefix = shellcmd.git(["rev-parse", "--show-prefix"], cwd=directory, ok=(0, 128))
    if prefix.returncode:
        if "not a git repository" in prefix.stderr:
            return None
        raise ScratchError(f"git cannot read {directory}: {one_line(prefix.stderr)}")
    trees = shellcmd.git(["worktree", "list", "--porcelain"], cwd=directory)
    root = trees.stdout.splitlines()[0].removeprefix("worktree ")
    twin = Path(root, prefix.stdout.rstrip("\n")).resolve()
    names = ("package.json", "package-lock.json")
    if twin == directory or not all(
        (twin / n).is_file()
        and (directory / n).is_file()
        and (twin / n).read_bytes() == (directory / n).read_bytes()
        for n in names
    ):
        return None
    packages = (_json(directory / "package-lock.json") or {}).get("packages", {})
    scripts = _scripts(directory)
    if {"preinstall", "install", "postinstall"} & set(scripts) or any(
        entry.get("link") for entry in packages.values()
    ):
        return None
    return twin


@contextlib.contextmanager
def _locked(directory):
    """Hold the install lock of `directory`: on the directory itself, so no lock file is left
    untracked."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _npm(args, directory, timeout, out):
    """`npm <args>` in `directory`, killed with this process: an install that outlived it would
    run on with the lock released."""
    name = f"`npm {' '.join(args)}`"
    if not shutil.which("npm"):
        raise ScratchError(f"{name} could not start: npm is not on PATH")
    code, _ = run_group(["npm", *args], directory, timeout, out=out, lifeline=True)
    if code:
        raise ScratchError(f"{name} failed in {directory}")


def _install(directory, timeout, out):
    """Make `directory`'s own node_modules hold what its lock pins. One npm finished before is
    brought up to date in place, only the changed packages replaced, since worktrees that link to
    it may be running; `npm ci` empties node_modules, so it is for a tree nobody can be using."""
    modules = directory / "node_modules"
    if modules.is_symlink():  # npm would write through it
        modules.unlink()
    if (modules / ".package-lock.json").is_file():
        # `--no-save` leaves package-lock.json as it is
        _npm(["install", "--no-save"], directory, timeout, out)
    if not _installed(directory):
        _npm(["ci"], directory, timeout, out)
    if not _installed(directory):
        raise ScratchError(
            f"`npm ci` exited 0 but {modules} does not hold what package-lock.json pins"
        )


def _link(directory, twin, timeout, out):
    """Make `directory`'s node_modules a link to `twin`'s, ignored by git, and run the package's
    own `prepare` as `npm ci` would (husky writes the worktree's git hooks there)."""
    modules = directory / "node_modules"
    if modules.is_symlink():
        modules.unlink()
    elif modules.exists():
        shutil.rmtree(modules)
    shellcmd.ensure_ignored(directory, "node_modules", "node_modules")
    modules.symlink_to(twin / "node_modules")
    if "prepare" in _scripts(directory):
        try:
            _npm(["run", "prepare"], directory, timeout, out)
        except BaseException:
            modules.unlink()  # so the next call runs it again
            raise


def install_node_deps(directory, timeout, out=None):
    """Give `directory` the node_modules its `package-lock.json` pins; the one install of the
    suites, the scratch run (#1445, #1502), the lane's worktree creation (#1624) and
    `merge-cleanup`. In a linked worktree whose manifests equal the primary checkout's that is a
    link to the primary's (#3155), brought up to date there first; otherwise it is `directory`'s
    own. npm does not run when it is already in place, and concurrent callers wait for one install.
    A failure raises `ScratchError`; a directory with no lockfile is left alone. With `out` (an
    open file) npm's output goes there."""
    directory = Path(directory).resolve()
    modules = directory / "node_modules"
    if not (directory / "package-lock.json").is_file():
        return
    try:
        with _locked(directory):
            if not modules.is_symlink() and _installed(directory):
                return
            twin = _primary_twin(directory)
            if not twin:
                _install(directory, timeout, out)
                return
            with _locked(twin):
                if not _installed(twin):
                    _install(twin, timeout, out)
            if modules.resolve() != (twin / "node_modules").resolve():
                _link(directory, twin, timeout, out)
    except (OSError, RuntimeError, shellcmd.CmdError) as exc:
        raise ScratchError(f"installing node_modules in {directory}: {exc}") from exc


def run_in_scratch_tree(root, rev, cmd, log, timeout, head=None):
    """`cmd` (a shell string) in a throwaway detached worktree of `root` at `rev`, with `head`
    merged in first when given (the merge commit uses the identity the repo is configured with).
    Each directory holding a tracked `package-lock.json` gets `install_node_deps` before `cmd`,
    since a bare worktree has no `node_modules` (#1445, #1502). Everything after the merge writes
    to `log`. Raises `ScratchError` on a failed add, a conflict, a failed install or a non-zero exit, the
    last one carrying the exit status as `code`."""
    scratch = tempfile.mkdtemp(prefix="scratch-run-")
    try:
        with shellcmd.scratch_worktree(root, rev, scratch):
            if head:
                merged = shellcmd.git(
                    ["merge", "--no-edit", head], cwd=scratch, ok=range(256)
                )
                if merged.returncode:
                    raise ScratchError(
                        f"merging {head} into {rev} failed: "
                        + one_line(merged.stderr or merged.stdout, 200)
                    )
            with Path(log).open("w") as out:
                listed = shellcmd.git(
                    [
                        "ls-files",
                        "-z",
                        "--",
                        "package-lock.json",
                        "*/package-lock.json",
                    ],
                    cwd=scratch,
                ).stdout
                for lock in sorted(x for x in listed.split("\0") if x):
                    try:
                        install_node_deps(
                            str(Path(scratch) / Path(lock).parent),
                            timeout,
                            out=out,
                        )
                    except ScratchError as exc:
                        raise ScratchError(f"{exc} (output in {log})") from None
                code, _ = run_group(["sh", "-c", cmd], scratch, timeout, out=out)
            if code:
                raise ScratchError(f"`{cmd}` failed (output in {log})", code=code)
    except shellcmd.CmdError as exc:
        raise ScratchError(str(exc)) from None
    except OSError as exc:
        raise ScratchError(f"{type(exc).__name__}: {exc}") from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _install_cli(directory, timeout, tail=20):
    """`scratch_run.py install <dir> <timeout-seconds>`: what the shell suites run before node, and
    the lane on a fresh worktree. Exit 0 when node_modules is in place or the tree has no lockfile;
    exit 1 with npm's last `tail`
    lines and the command to re-run when it did not, so a failed install is never read as a bare
    worktree. A directory that does not exist is a failure, never "no lockfile"."""
    if not directory or not Path(directory).is_dir():
        print(
            f"cannot install Node dependencies: {directory!r} is not a directory",
            file=sys.stderr,
        )
        return 1
    with tempfile.TemporaryFile(mode="w+") as out:
        try:
            install_node_deps(directory, timeout, out=out)
        except ScratchError as exc:
            out.seek(0)
            last = "".join(out.readlines()[-tail:])
            print(
                f"{exc}\n{last}re-run: "
                + shlex.join(
                    [
                        "python3",
                        __file__,
                        "install",
                        str(Path(directory).resolve()),
                        str(timeout),
                    ]
                ),
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "install" or not sys.argv[3].isdigit():
        sys.exit("usage: scratch_run.py install <dir> <timeout-seconds>")
    sys.exit(_install_cli(sys.argv[2], int(sys.argv[3])))
