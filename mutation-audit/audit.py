#!/usr/bin/env python3
"""Pass one of mutation-audit: parse `mutmut results` text (Python) or a
StrykerJS JSON report (`.mjs`/`.js`) into candidate rows, and suggest target
modules when none is given.

mutmut 3.x has no structured per-mutant export: `mutmut results --all true`
text is the stable contract, one line per mutant,
`    <module>.x_<func>__mutmut_<N>: <status>`. The parser never fills the real
source line: `mutmut show <mutant>` gives a diff normalized to the isolated
mutant, so SKILL.md's judgment pass reads the target module for
`line`/`before`/`after`/`failure`.

A status that is neither killed nor a finding (`timeout`, `suspicious`,
`skipped`) raises `Inconclusive`: ignoring it would read as a clean run.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / ".." / "all-audits" / "harness"))
import auditlib

_RESULT_LINE_RE = re.compile(
    r"^\s*(?P<module>[\w.]+)\.x_(?P<func>\w+?)__mutmut_(?P<id>\d+):\s*(?P<status>.+?)\s*$"
)


def parse_mutmut_results(text):
    """Candidate rows for the surviving mutants in `mutmut results --all true` text.
    `file` is guessed from the dotted module name and `line` is None: SKILL.md's
    judgment pass fills both."""
    rows = []
    killed_count = 0
    survived_count = 0
    no_coverage_count = 0
    for line in text.splitlines():
        m = _RESULT_LINE_RE.match(line)
        if not m:
            continue
        status = m.group("status").strip().lower()
        if status == "killed":
            killed_count += 1
            continue
        module = m.group("module")
        func = m.group("func")
        mutant = f"{module}.x_{func}__mutmut_{m.group('id')}"
        if status == "survived":
            survived_count += 1
            bucket, extra = (
                "rewrite",
                {"mutant": mutant, "killed": False, "survived": True},
            )
        elif status == "no tests":
            no_coverage_count += 1
            bucket, extra = (
                "no-coverage",
                {"mutant": mutant, "killed": False, "survived": False},
            )
        else:
            raise Inconclusive(
                f"mutant {mutant} has status {status!r}, which this audit does not judge"
            )
        row = auditlib.finding(
            bucket,
            module.replace(".", "/") + ".py",
            None,
            "surviving-mutant",
            f"mutant survives in {func}() ({mutant})",
            **extra,
        )
        rows.append(row)
    return stamp_counts(rows, killed_count, survived_count, no_coverage_count)


def stamp_counts(rows, killed_count, survived_count, no_coverage_count):
    """Stamp the run's three counts on every row's `extra`, the keys the
    all-audits driver's mutation tally reads. Both parsers end here."""
    for row in rows:
        row["extra"]["killed_count"] = killed_count
        row["extra"]["survived_count"] = survived_count
        row["extra"]["no_coverage_count"] = no_coverage_count
    return rows


class Inconclusive(Exception):
    """The audit could not produce a verdict: distinct from a clean run."""


INCONCLUSIVE_EXIT = 3

# Stryker statuses that carry no verdict of their own: its own score leaves
# them out of the tally, so they are neither killed nor a finding.
_STRYKER_NOT_RUN = frozenset({"CompileError", "Ignored"})


def parse_or_inconclusive(text):
    """`parse_mutmut_results`, but text holding no mutant line at all (mutmut
    absent, misconfigured, or crashed before reporting) raises `Inconclusive`
    instead of returning `[]`, which reads as a clean run."""
    if not any(_RESULT_LINE_RE.match(line) for line in text.splitlines()):
        raise Inconclusive(
            "no mutant lines in mutmut's results; mutmut did not report a run"
        )
    return parse_mutmut_results(text)


def run_bounded(args, target):
    """Run `args` to completion in its own process group and return the
    `CompletedProcess`. Past `MUTATION_AUDIT_TIMEOUT` seconds (default 3600)
    the tree and group are killed and `Inconclusive` raised; on any other
    interruption they are killed and it is re-raised: killing only the direct
    child would leave the tool's processes writing into the audited checkout.
    A tool that cannot start is `Inconclusive` too."""
    limit = float(os.environ.get("MUTATION_AUDIT_TIMEOUT", "3600"))
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise Inconclusive(
            f"{auditlib.tool_failure(args[0], exc)}; nothing was mutated (target {target})"
        ) from None
    try:
        out, err = proc.communicate(timeout=limit)
    except BaseException as exc:
        auditlib.kill_tree(proc.pid)
        os.killpg(proc.pid, signal.SIGKILL)  # reparented members of the group
        proc.communicate()
        if not isinstance(exc, subprocess.TimeoutExpired):
            raise
        raise Inconclusive(
            f"`{' '.join(args)}` timed out after {limit:g}s (target {target})"
        ) from None
    return subprocess.CompletedProcess(args, proc.returncode, out, err)


def _concurrency():
    """Workers one mutation tool may start: `MUTATION_CONCURRENCY`, default 2
    (why and how to size it: SKILL.md § Whole-repo mode). A value that is not
    a positive integer raises `Inconclusive` before anything starts."""
    raw = os.environ.get("MUTATION_CONCURRENCY", "2")
    if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
        raise Inconclusive(
            f"MUTATION_CONCURRENCY must be a positive integer, got {raw!r}"
        )
    return raw


def output_tail(run):
    return "\n".join((run.stdout + run.stderr).strip().splitlines()[-5:])


def run_mutmut(target):
    """Run the pinned mutmut (`$MUTMUT_BIN`, else the skills repo's `.venv`,
    whose pytest it runs the suite with) in the cwd and return its `results
    --all true` text. Raises `Inconclusive` when mutmut is not installed, a
    command fails or one times out. Never installs anything. `target` is for
    the messages only: what mutmut mutates is the `source_paths` config
    SKILL.md step 3 writes."""
    mutmut = auditlib.python_tool("mutmut", "MUTMUT_BIN")
    run = run_bounded([mutmut, "run", "--max-children", _concurrency()], target)
    if run.returncode != 0:
        raise Inconclusive(
            f"mutmut run failed (exit {run.returncode}) (target {target}):\n{output_tail(run)}"
        )
    res = run_bounded([mutmut, "results", "--all", "true"], target)
    if res.returncode != 0:
        raise Inconclusive(
            f"mutmut results failed (exit {res.returncode}): {res.stderr.strip()}"
        )
    return res.stdout


def parse_stryker_report(text):
    """Parse a StrykerJS `json` reporter report into surviving-mutant rows.

    `Survived` -> `rewrite`, `NoCoverage` -> `no-coverage`; `Killed` and
    `Timeout` (a hung mutant was caught) count as killed. `CompileError` and
    `Ignored` never ran, and Stryker's own score leaves them out too. Any other
    status raises `Inconclusive`, and so does a report in which no mutant was
    judged: `[]` is for a run whose every mutant was killed. Unlike mutmut,
    the report carries the real source `line`.
    """
    try:
        report = json.loads(text)
        files = report["files"]
    except (ValueError, KeyError, TypeError) as e:
        raise Inconclusive(
            f"not a Stryker JSON report ({type(e).__name__}: {e})"
        ) from None
    rows = []
    killed_count = survived_count = no_coverage_count = 0
    for path, entry in files.items():
        for m in entry["mutants"]:
            status = m["status"]
            if status in ("Killed", "Timeout"):
                killed_count += 1
                continue
            if status in _STRYKER_NOT_RUN:
                continue
            line = m["location"]["start"]["line"]
            mutant = f"{path}:{line}:{m['mutatorName']}#{m['id']}"
            if status == "Survived":
                survived_count += 1
                bucket, extra = (
                    "rewrite",
                    {"mutant": mutant, "killed": False, "survived": True},
                )
            elif status == "NoCoverage":
                no_coverage_count += 1
                bucket, extra = (
                    "no-coverage",
                    {"mutant": mutant, "killed": False, "survived": False},
                )
            else:
                raise Inconclusive(
                    f"mutant {mutant} has status {status!r}, which this audit does not judge"
                )
            rows.append(
                auditlib.finding(
                    bucket,
                    path,
                    line,
                    "surviving-mutant",
                    f"mutant survives at {path}:{line} ({m['mutatorName']}, {mutant})",
                    **extra,
                )
            )
    if killed_count + survived_count + no_coverage_count == 0:
        raise Inconclusive(
            "Stryker's report holds no judged mutant; it did not mutate the target"
        )
    rows.sort(
        key=lambda r: (
            r["file"],
            r["line"],
            int(r["extra"]["mutant"].rsplit("#", 1)[1]),
        )
    )
    return stamp_counts(rows, killed_count, survived_count, no_coverage_count)


def js_test_file(target):
    return next(
        (t for t in sorted(sibling_tests(target) or ()) if Path(t).is_file()), None
    )


def run_stryker(target, mutate=None):
    """Run the pinned StrykerJS (`$STRYKER_BIN`, else the skills repo's `node_modules`)
    on one `.mjs`/`.js` target from the cwd and return its JSON report text. Raises
    `Inconclusive` when Stryker is not installed, the sibling test file is missing,
    Stryker fails or outlives `MUTATION_AUDIT_TIMEOUT`, or it wrote no report.

    Only the target's own test file is passed: the tap runner's workers write
    `stryker-output-<pid>.json` into the shared sandbox root, which a test that lists
    the repo root reads as false kills. The JSON report goes to a temp dir through a
    config file passed by path, so no `reports/` lands in the audited checkout.
    """
    test_file = js_test_file(target)
    if test_file is None:
        raise Inconclusive(
            f"no sibling test file for {target} (looked for <stem>.test.mjs and <stem>.test.js); nothing to mutate against"
        )
    with tempfile.TemporaryDirectory() as out:
        report = str(Path(out) / "report.json")
        conf = str(Path(out) / "stryker.conf.json")
        with Path(conf).open("w", encoding="utf-8") as f:
            json.dump({"jsonReporter": {"fileName": report}}, f)
        args = [
            auditlib.node_tool("stryker", "STRYKER_BIN"),
            "run",
            conf,
            "--testRunner",
            "tap",
            "--coverageAnalysis",
            "perTest",
            "--mutate",
            mutate or target,
            "--testFiles",
            test_file,
            "--reporters",
            "clear-text,json",
            "--concurrency",
            _concurrency(),
        ]
        run = run_bounded(args, target)
        if run.returncode != 0:
            raise Inconclusive(
                f"stryker run failed (exit {run.returncode}) (target {target}):\n{output_tail(run)}"
            )
        try:
            with Path(report).open(encoding="utf-8") as f:
                return f.read()
        except OSError:
            raise Inconclusive(
                f"stryker run wrote no JSON report (target {target})"
            ) from None


def sibling_tests(p):
    """The test paths for a mutation-worthy source module `p` (beside it, or
    under a root `tests/` tree), or `None` when `p` is not a worthy source
    module: an `__init__.py`, a test file, or anything under a skip/fixture
    dir. The one predicate `suggest_candidates` and `no_test_modules` share,
    so the two cannot drift apart.
    """
    if auditlib.is_test_or_fixture(p):
        return None
    parts = p.split("/")
    dirs, name = parts[:-1], parts[-1]
    stem = name[: name.rindex(".")]
    if name.endswith(auditlib.JS_SUFFIXES):
        return {
            "/".join([*dirs, f"{stem}.test.mjs"]),
            "/".join([*dirs, f"{stem}.test.js"]),
        }
    # A `src/` layout keeps tests in a root `tests/` tree: flat, or mirroring
    # the module's path below `src/` (below the repo root, with no `src/`).
    mirror = dirs[1:] if dirs[:1] == ["src"] else dirs
    return {
        "/".join([*base, leaf])
        for base in (dirs, ["tests"], ["tests", *mirror])
        for leaf in (f"test_{name}", f"{stem}_test.py")
    }


def _source_paths(root):
    return auditlib.walk_source(root, (".py", *auditlib.JS_SUFFIXES))


def suggest_candidates(paths):
    """The sorted worthy source modules in `paths` (see `sibling_tests`) with a
    test file also in `paths`: the mutation tool needs a suite to mutate
    against. Never falls back to "everything": no testable module returns `[]`.
    """
    pathset = set(paths)
    candidates = []
    for p in paths:
        siblings = sibling_tests(p)
        if siblings is not None and siblings & pathset:
            candidates.append(p)
    return sorted(candidates)


def no_test_modules(paths):
    """The worthy source modules in `paths` with no sibling test, sorted and
    uncapped: a module the tool cannot mutate is 0% coverage, not something
    to drop silently.
    """
    pathset = set(paths)
    return sorted(
        p
        for p in paths
        if (siblings := sibling_tests(p)) is not None and not (siblings & pathset)
    )


def plan(repo):
    """What a mutation sweep of `repo` works from, in one walk: `candidates` (as
    `suggest_candidates`), `no_tests` (worthy modules with no test), `total` (the worthy
    modules) and `siblings` ({candidate: its possible sibling test paths, sorted}). The
    all-audits driver's one entry, so it never reaches `sibling_tests`.
    """
    paths = _source_paths(repo)
    candidates = suggest_candidates(paths)
    return {
        "candidates": candidates,
        "no_tests": no_test_modules(paths),
        "total": sum(1 for p in paths if sibling_tests(p) is not None),
        "siblings": {c: sorted(sibling_tests(c)) for c in candidates},
    }


def main(argv):
    if argv[1:2] in (["--suggest"], ["--no-tests"]):
        planned = plan(argv[2] if len(argv) > 2 else ".")
        if argv[1] == "--suggest":
            for candidate in planned["candidates"]:
                print(json.dumps({"candidate": candidate}))
        else:
            print(
                json.dumps({"no_tests": planned["no_tests"], "total": planned["total"]})
            )
        return
    try:
        if argv[1:2] == ["--run"]:
            if len(argv) < 3:
                print(
                    "usage: audit.py --run <target-module.py|.mjs|.js>", file=sys.stderr
                )
                sys.exit(1)
            if argv[2].endswith(auditlib.JS_SUFFIXES):
                rows = parse_stryker_report(run_stryker(argv[2]))
            else:
                rows = parse_or_inconclusive(run_mutmut(argv[2]))
            for row in rows:
                print(json.dumps(row))
            return
        auditlib.run_cli(argv, parse_or_inconclusive)
    except Inconclusive as e:
        print(f"INCONCLUSIVE: {e}", file=sys.stderr)
        sys.exit(INCONCLUSIVE_EXIT)


if __name__ == "__main__":
    main(sys.argv)
