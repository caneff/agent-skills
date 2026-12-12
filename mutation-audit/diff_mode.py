#!/usr/bin/env python3
"""mutation-audit's diff-scoped mode: mutate only the lines a branch changed.

    diff_mode.py --diff <base>

Run inside the repo. The change is `<merge base of base and HEAD>..HEAD`.
Python files go through cosmic-ray narrowed by `cr-filter-git`, in a throwaway
worktree of HEAD, because cosmic-ray edits the file it mutates in place; `.mjs`
and `.js` files go through StrykerJS with `--mutate <file>:<from>-<to>`.

Survivors are JSON rows on stdout, one finding each; what was and was not
checked is on stderr, one `diff:` line per file. Survivors are information and
exit 0. Exit 3 is INCONCLUSIVE: some file could not be judged. Why cosmic-ray
and not mutmut: `docs/research/2026-12-12-diff-scoped-mutation-trial.md`.
"""

import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import audit
import auditlib
import shellcmd

_SUFFIXES = (".py", *auditlib.JS_SUFFIXES)
_HUNK_RE = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")

# `cr-filter-git` parses a bare `git diff`, so the user's prefix, color and
# path-quoting settings are overridden for every git call this process starts.
_GIT_CONFIG = {
    "diff.noprefix": "false",
    "diff.mnemonicprefix": "false",
    "color.diff": "false",
    "color.ui": "false",
    "core.quotePath": "false",
}
_GIT_PLAIN_DIFF = {"GIT_CONFIG_COUNT": str(len(_GIT_CONFIG))} | {
    f"GIT_CONFIG_{part}_{n}": value
    for n, pair in enumerate(_GIT_CONFIG.items())
    for part, value in zip(("KEY", "VALUE"), pair, strict=True)
}
# What Stryker's `--mutate` reads as a pattern or a list, not as a file name.
_GLOB_RE = re.compile(r"[\[\]{}()*?!,]")


def _git(*args):
    run = subprocess.run(["git", *args], capture_output=True, text=True)
    if run.returncode != 0:
        raise audit.Inconclusive(f"git {' '.join(args)} failed: {run.stderr.strip()}")
    return run.stdout


def changed_ranges(diff):
    """{path: [(first, last), ...]} of the lines a `git diff -U0` adds or
    rewrites, in the new file's numbering. A file whose hunks only delete maps
    to `[]`; a deleted file is absent."""
    files, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
            if path:
                files[path] = []
        elif path and (m := _HUNK_RE.match(line)):
            start, length = int(m.group(1)), int(m.group(2) or 1)
            if length:
                files[path].append((start, start + length - 1))
    return files


def _run_checked(args, target, what):
    run = audit.run_bounded(args, target)
    if run.returncode != 0:
        raise audit.Inconclusive(
            f"{what} failed (exit {run.returncode}):\n{audit.output_tail(run)}"
        )
    return run.stdout


@contextmanager
def _head_worktree(top):
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with shellcmd.scratch_worktree(top, "HEAD", str(Path(tmp, "tree"))) as tree:
                # Untracked installs the tests may need; a worktree has neither.
                for name in (".venv", "node_modules"):
                    if Path(top, name).is_dir() and not Path(tree, name).exists():
                        Path(tree, name).symlink_to(Path(top, name))
                try:
                    yield tree
                finally:
                    os.chdir(top)
        except shellcmd.CmdError as e:
            raise audit.Inconclusive(str(e)) from None


def judge_dump(path, dump, ranges):
    """Judge one `cosmic-ray dump`: (survivor rows, killed count). A mutant
    neither killed nor survived, and not filtered out, raises `Inconclusive`.
    So does one filtered out although it sits on a changed line of `ranges`:
    `cr-filter-git` then read another diff than ours."""
    rows, killed = [], 0
    for line in dump.splitlines():
        item, result = json.loads(line)
        outcome = result and result.get("worker_outcome")
        mutation = item["mutations"][0]
        if outcome == "skipped":
            start, end = mutation["start_pos"][0], mutation["end_pos"][0]
            if any(start <= last and first <= end for first, last in ranges):
                raise audit.Inconclusive(
                    f"cr-filter-git skipped a mutant on a changed line, {path}:{start}"
                )
        if outcome in ("skipped", "no-test"):
            continue
        verdict = result and result.get("test_outcome")
        number, operator = mutation["start_pos"][0], mutation["operator_name"]
        mutant = f"{path}:{number}:{operator}#{mutation['occurrence']}"
        if outcome == "normal" and verdict == "killed":
            killed += 1
        elif outcome == "normal" and verdict == "survived":
            rows.append(
                auditlib.finding(
                    "rewrite",
                    path,
                    number,
                    "surviving-mutant",
                    f"mutant survives at {path}:{number} ({operator}, {mutant})",
                    mutant=mutant,
                    killed=False,
                    survived=True,
                    diff=result.get("diff") or "",
                )
            )
        else:
            raise audit.Inconclusive(f"mutant {mutant} was not judged ({outcome})")
    return audit.stamp_counts(rows, killed, len(rows), 0), killed


def _python_file(top, base, path, tests, ranges):
    """(rows, mutants judged) for one changed Python module."""
    cosmic = auditlib.python_tool("cosmic-ray", "COSMIC_RAY_BIN")
    git_filter = auditlib.python_tool("cr-filter-git", "CR_FILTER_GIT_BIN")
    python = str(Path(cosmic).parent / "python")
    command = [python, "-m", "pytest", "-x", "-q", *tests]
    with _head_worktree(top) as tree, tempfile.TemporaryDirectory() as work:
        os.chdir(tree)
        # cosmic-ray reads any non-zero exit as a killed mutant, so a test
        # that is already red would report a perfect score.
        started = time.monotonic()
        _run_checked(command, path, f"the unmutated test run ({' '.join(tests)})")
        # A timed-out mutant counts as killed, so the limit is generous.
        limit = 5 * (time.monotonic() - started) + 10
        config, session = str(Path(work, "cr.toml")), str(Path(work, "cr.sqlite"))
        Path(config).write_text(
            "[cosmic-ray]\n"
            f"module-path = {json.dumps(path)}\n"
            f"timeout = {limit:.1f}\n"
            "excluded-modules = []\n"
            f"test-command = {json.dumps(shlex.join(command))}\n"
            '[cosmic-ray.distributor]\nname = "local"\n'
            f"[cosmic-ray.filters.git-filter]\nbranch = {json.dumps(base)}\n",
            encoding="utf-8",
        )
        _run_checked([cosmic, "init", config, session], path, "cosmic-ray init")
        _run_checked([git_filter, session, "--config", config], path, "cr-filter-git")
        _run_checked([cosmic, "exec", config, session], path, "cosmic-ray exec")
        dump = _run_checked([cosmic, "dump", session], path, "cosmic-ray dump")
    rows, killed = judge_dump(path, dump, ranges)
    return rows, killed + len(rows)


def _js_file(path, ranges):
    """(rows, mutants judged) for one changed `.mjs`/`.js` module."""
    if _GLOB_RE.search(path):
        raise audit.Inconclusive(
            "Stryker reads it as a pattern, so its line ranges cannot be given"
        )
    mutate = ",".join(f"{path}:{first}-{last}" for first, last in ranges)
    report = audit.run_stryker(path, mutate)
    # Stryker exits 0 with no file entry when the ranges hold no mutant.
    files = json.loads(report).get("files")
    if files == {}:
        return [], 0
    rows = audit.parse_stryker_report(report)
    judged = sum(
        m["status"] in ("Killed", "Timeout", "Survived", "NoCoverage")
        for f in files.values()
        for m in f["mutants"]
    )
    return rows, judged


def run_diff(base):
    """Mutate the change since `base` in the repo at the cwd. Prints the rows
    and the per-file lines; returns the exit status."""

    def say(text):
        print(f"diff: {text}", file=sys.stderr)

    top = _git("rev-parse", "--show-toplevel").strip()
    os.chdir(top)
    merge_base = _git("merge-base", base, "HEAD").strip()
    dirty = _git("status", "--porcelain", "--untracked-files=all").splitlines()
    dirty = [line[3:] for line in dirty if line.endswith(_SUFFIXES)]
    if dirty:
        raise audit.Inconclusive(
            f"uncommitted source, which HEAD does not hold; commit first: {', '.join(dirty)}"
        )
    changed = changed_ranges(
        _git(
            "-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff",
            "--src-prefix=a/", "--dst-prefix=b/", merge_base, "HEAD",
        )
    )  # fmt: skip
    modules = [p for p in sorted(changed) if p.endswith(_SUFFIXES)]
    if not modules:
        say("no .py, .mjs or .js source module changed: nothing was mutated")
    status = 0
    for path in modules:
        siblings = audit.sibling_tests(path)
        if siblings is None:
            say(f"{path}: not checked: a test, fixture or __init__ file")
            continue
        tests = sorted(t for t in siblings if Path(t).is_file())
        if not changed[path]:
            say(f"{path}: not checked: the change only deletes lines")
            continue
        if not tests:
            say(f"{path}: not checked: no sibling test file")
            continue
        try:
            if path.endswith(".py"):
                rows, judged = _python_file(top, merge_base, path, tests, changed[path])
            else:
                rows, judged = _js_file(path, changed[path])
        except audit.Inconclusive as e:
            say(f"{path}: INCONCLUSIVE: {e}")
            status = audit.INCONCLUSIVE_EXIT
            continue
        for row in rows:
            print(json.dumps(row))
        if judged:
            say(f"{path}: {judged} mutants on the changed lines, {len(rows)} survived")
        else:
            say(f"{path}: no mutant on the changed lines: nothing was checked")
    say("information only: a survivor never blocks a commit or a merge")
    return status


def _stop(signum, _frame):
    # An exception, so the throwaway worktree and the test runs are cleaned up.
    sys.exit(128 + signum)


def main(argv):
    if len(argv) != 3 or argv[1] != "--diff":
        print("usage: diff_mode.py --diff <base>", file=sys.stderr)
        return 2
    for stop in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(stop, _stop)
    # A stale .pyc must not stand in for a mutated file.
    os.environ.update(_GIT_PLAIN_DIFF, PYTHONDONTWRITEBYTECODE="1")
    os.environ.pop("GIT_EXTERNAL_DIFF", None)
    try:
        return run_diff(argv[2])
    except audit.Inconclusive as e:
        print(f"INCONCLUSIVE: {e}", file=sys.stderr)
        return audit.INCONCLUSIVE_EXIT


if __name__ == "__main__":
    sys.exit(main(sys.argv))
