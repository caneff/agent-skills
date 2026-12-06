#!/usr/bin/env python3
"""Pass one of performance: a recorded test run and the source in, findings
rows out.

**Test cost.** A recording ranks the slowest tests and the slowest suites (a
suite is a test file). A recording is either a durations JSON (`--durations`,
shape in `fixtures/durations.json`) or a recording directory (`--recording`):
the `junit.xml` a suite run wrote and the `run.json` stamp `--record` wrote
around that run. Each row names the test, its seconds, and the units it is the
only test to cover, from the durations file's `covers` or from the per-test
coverage contexts the stamp names; where neither exists the row says why sole
coverage is not determined. This module never times a test: it reads a
recording, and a test that has no `seconds` number emits no finding (spec
#2012 Q3). A recording in which no test was measured fails the audit.

A recording carries the 1-minute load it was taken under and is refused above
`MAX_LOAD`; a recording with no load is refused, never filled with the current
load. Inside an all-audits sweep the recording must carry this sweep's id (the
run directory three levels above an audit's manifest path), so a file from an
earlier sweep is never read as this one's; outside a sweep it must be under
`MAX_AGE` seconds old.

**Code patterns.** Python source is read, not run: a process spawn or a network
call inside a loop, a loop-invariant parse, a loop over the same collection
inside a loop over it (or one that the outer loop grows). Every such row is
`basis: "read, not timed"`. A repo with no Python gets one `lens-not-run` row.

**Tool latency** and **shipped runtime** run under `--time`, never from a
recording: `time_command` takes the clock and the runner as arguments (a test
stubs both), repeats a command, and `tool_rows` reports median and worst per
tool. `runtime_rows` reads the repo's `perf-baseline.json` and runs the timing
script it names; a finding is a measured number against the baseline's. A
repo in `SHIPPING_REPOS` with no such file or script gets one
`no-timing-script` finding and nothing else from the lens.

Every row is `bucket: unsure`; the judgment pass (SKILL.md) assigns the
bucket. An input that cannot be read, or a lens that measured nothing, raises
`DurationsFailed`, never an empty list (defect class 1).
"""

import argparse
import ast
import collections
import json
import os
import re
import shlex
import sqlite3
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib
import shellcmd  # auditlib puts common/ on the path

# The one home of the load ceiling: flow/claude/MACHINE-LOAD.md's limit.
MAX_LOAD = 24.0
MAX_AGE = 3600  # seconds: how old a recording made outside a sweep may be
MIN_TEST_SECONDS = 1.0
MIN_SUITE_SECONDS = 5.0
TOP = 20
WAIT_SECONDS = 540  # how long `--run` waits for a sweep's recording to appear
POLL_SECONDS = 10
STAMP = "run.json"
JUNIT = "junit.xml"
READ_NOT_TIMED = "read, not timed"

# The one home of the shipping-repo list: the repos whose page or script the
# shipped-runtime lens times.
SHIPPING_REPOS = {
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
}
BASELINE_FILE = "perf-baseline.json"
RUNS = 5


class DurationsFailed(RuntimeError):
    """The recording could not be read, or is not a measurement of this run."""


class LoadTooHigh(RuntimeError):
    """The box was busier than the limit, so timings above it are not reported."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_load(load):
    """Return `load`, or raise `LoadTooHigh` when it is above `MAX_LOAD`."""
    if load > MAX_LOAD:
        raise LoadTooHigh(f"load {load:.1f} is above the limit {MAX_LOAD:g}")
    return load


def lens_not_run(lens, why, file=""):
    """The one row a lens emits when it produced no timing or read."""
    return auditlib.finding(
        "unsure",
        file,
        1,
        "lens-not-run",
        f"{lens}: not run: {why}",
        lens=lens,
        why=why,
    )


def validate_recording(recording, now, load, fresh=True):
    """Check a recording carries a load under the limit and, when `fresh`,
    was measured within `MAX_AGE` of `now`."""
    if not isinstance(recording, dict) or not isinstance(recording.get("tests"), list):
        raise DurationsFailed("durations recording has no `tests` list")
    if not _is_number(recording.get("load_1min")):
        raise DurationsFailed(
            "recording has no numeric `load_1min`: refused, never filled "
            "with the current load"
        )
    if fresh:
        if not _is_number(recording.get("measured_at")):
            raise DurationsFailed("durations recording has no numeric `measured_at`")
        age = now - recording["measured_at"]
        if age < 0 or age > MAX_AGE:
            raise DurationsFailed(
                f"durations recording is {age:.0f} s old: not from this run "
                f"(limit {MAX_AGE} s)"
            )
    check_load(recording["load_1min"])
    check_load(load)


def parse_junit(path, files):
    """The `tests` list of a recording from a JUnit XML: `{test, file,
    classname, name, seconds, skipped}` per testcase. `files` is the set of
    repo-relative paths a classname may name (`tests.test_app` ->
    `tests/test_app.py`)."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise DurationsFailed(f"junit file {path} could not be read: {exc}") from None
    tests = []
    for case in root.iter("testcase"):
        classname, name = case.get("classname", ""), case.get("name", "")
        parts = classname.split(".")
        file = case.get("file") or next(
            (
                cand
                for k in range(len(parts), 0, -1)
                if (cand := "/".join(parts[:k]) + ".py") in files
            ),
            "/".join(parts) + ".py",
        )
        try:
            seconds = float(case.get("time"))
        except (TypeError, ValueError):
            seconds = None
        tests.append(
            {
                "test": f"{file}::{name}",
                "file": file,
                "classname": classname,
                "name": name,
                "seconds": seconds,
                "skipped": case.find("skipped") is not None,
            }
        )
    if not tests:
        raise DurationsFailed(f"junit file {path} has no testcase")
    return tests


def _def_line(root, file, test):
    """The line of `def <test name>` in `file`, else 1."""
    name = test.rsplit("::", 1)[-1].split("[")[0]
    try:
        with (Path(root) / file).open(encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                if re.match(rf"\s*(?:async\s+)?def\s+{re.escape(name)}\b", line):
                    return lineno
    except (OSError, UnicodeDecodeError, TypeError):
        pass
    return 1


def _sole_covers(tests):
    """`({test id: units only it covers}, {test id: why not determined})` from
    each test's `covers` list. A map missing for any test proves nothing, so
    then every test is not determined."""
    if not all(isinstance(t.get("covers"), list) for t in tests):
        why = "the recording carries no per-test coverage map"
        return {t["test"]: None for t in tests}, {t["test"]: why for t in tests}
    owners = {}
    for t in tests:
        for unit in t["covers"]:
            owners.setdefault(unit, []).append(t["test"])
    return {
        t["test"]: [u for u in t["covers"] if owners[u] == [t["test"]]] for t in tests
    }, {}


def _ranges(lines):
    """`[1, 2, 3, 7]` -> `"1-3,7"`."""
    out, start, prev = [], None, None
    for n in sorted(lines):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if prev > start else f"{start}")
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if prev > start else f"{start}")
    return ",".join(out)


def _numbits_lines(numbits):
    return [
        i * 8 + bit
        for i, byte in enumerate(numbits)
        for bit in range(8)
        if byte >> bit & 1
    ]


def context_sole_covers(db_path, root, tests):
    """`(sole, why)` as `_sole_covers` gives, from coverage.py's data file at
    `db_path` recorded with `dynamic_context = test_function`. A unit is
    `<file>:<lines>`: the lines only that test's context ran, one unit per
    file. A test matches the context whose name ends its `classname.name`.
    No per-test context at all leaves every test not determined; a test that
    matches no context, or several, is not determined alone."""
    every = [t["test"] for t in tests]
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            contexts = dict(con.execute("select id, context from context"))
            files = dict(con.execute("select id, path from file"))
            arcs = con.execute(
                "select file_id, context_id, fromno, tono from arc"
            ).fetchall()
            bits = con.execute(
                "select file_id, context_id, numbits from line_bits"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise DurationsFailed(
            f"coverage data {db_path} could not be read: {exc}"
        ) from None
    named = {i: c for i, c in contexts.items() if c}
    if not named:
        why = (
            f"{db_path} holds no per-test coverage context: the run did not set "
            "`dynamic_context = test_function`"
        )
        return dict.fromkeys(every), dict.fromkeys(every, why)
    ran = collections.defaultdict(set)  # (context id, file) -> lines
    for file_id, ctx, fromno, tono in arcs:
        ran[ctx, file_id].update(n for n in (fromno, tono) if n > 0)
    for file_id, ctx, numbits in bits:
        ran[ctx, file_id].update(_numbits_lines(numbits))
    owners = collections.Counter(
        (file_id, line)
        for (ctx, file_id), lines in ran.items()
        if ctx in named
        for line in lines
    )
    sole, why = {}, {}
    for t in tests:
        key = f"{t.get('classname', '')}.{t.get('name', '').split('[')[0]}"
        hits = [i for i, c in named.items() if key == c or key.endswith("." + c)]
        if len(hits) != 1:
            sole[t["test"]] = None
            why[t["test"]] = (
                "no coverage context matches this test (it ran no measured line, "
                "or its name did not map)"
                if not hits
                else f"{len(hits)} coverage contexts match this test"
            )
            continue
        units = []
        for (ctx, file_id), lines in sorted(
            ran.items(), key=lambda kv: files[kv[0][1]]
        ):
            if ctx != hits[0]:
                continue
            only = [n for n in lines if owners[file_id, n] == 1]
            if only:
                path = files[file_id]
                rel = os.path.relpath(path, root) if Path(path).is_absolute() else path
                units.append(f"{rel}:{_ranges(only)}")
        sole[t["test"]] = units
    return sole, why


def cost_rows(tests, root=None, load=None, sole=None, sole_why=None):
    """`slow-test` and `slow-suite` rows from a recording's `tests`. A test
    whose `seconds` is not a non-negative number is not measured and gets no
    row; a recording with no measured test raises. `sole` (and `sole_why`)
    default to the tests' own `covers` maps."""
    tests = [t for t in tests if isinstance(t, dict) and "test" in t]
    if sole is None:
        sole, sole_why = _sole_covers(tests)
    sole_why = sole_why or {}
    measured = [t for t in tests if _is_number(t.get("seconds")) and t["seconds"] >= 0]
    if not measured:
        raise DurationsFailed("no test in the recording has a measured time")
    measured.sort(key=lambda t: -t["seconds"])
    ran = {"load_1min": load, "max_load": MAX_LOAD}
    rows = []
    for rank, t in enumerate(measured, 1):
        if t["seconds"] < MIN_TEST_SECONDS or rank > TOP:
            break
        file = t.get("file", "")
        covers = sole.get(t["test"])
        summary = (
            f"{t['test']} took {t['seconds']:g} s (rank {rank} of {len(measured)})"
        )
        extra = {}
        if covers is None:
            extra["sole_covers_why"] = sole_why.get(t["test"], "no coverage map")
            summary += f"; sole coverage: not determined ({extra['sole_covers_why']})"
        rows.append(
            auditlib.finding(
                "unsure",
                file,
                _def_line(root, file, t["test"]) if root else 1,
                "slow-test",
                summary,
                test=t["test"],
                seconds=t["seconds"],
                rank=rank,
                sole_covers=covers,
                **extra,
                **ran,
            )
        )
    totals = collections.Counter()
    for t in measured:
        totals[t.get("file", "")] += t["seconds"]
    for file, total in totals.most_common():
        if total >= MIN_SUITE_SECONDS:
            total = round(total, 3)
            rows.append(
                auditlib.finding(
                    "unsure",
                    file,
                    1,
                    "slow-suite",
                    f"{file} took {total:g} s over its measured tests",
                    seconds=total,
                    tests=sum(1 for t in measured if t.get("file", "") == file),
                    **ran,
                )
            )
    return rows


SPAWN = {
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "os.system",
    "os.popen",
}
NETWORK_PREFIXES = ("requests.", "httpx.", "aiohttp.", "urllib3.")
NETWORK = {"urllib.request.urlopen", "urlopen", "urllib.request.urlretrieve"}
PARSERS = {
    "json.load",
    "json.loads",
    "yaml.safe_load",
    "yaml.load",
    "tomllib.load",
    "tomllib.loads",
    "ast.parse",
    "ET.parse",
    "ElementTree.parse",
}
GROWERS = {"append", "extend", "add", "insert", "update"}
COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
SKIPPED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return ""


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _inside(nodes):
    """Every node under `nodes`, not descending into a def, class or lambda."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SKIPPED):
            stack.extend(ast.iter_child_nodes(node))


def _variant_names(loop_targets, body):
    """Names whose value can change per iteration: the loop target and every
    name bound from one, to a fixed point."""
    variant = set(loop_targets)
    changed = True
    while changed:
        changed = False
        for node in _inside(body):
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and node.value:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.With):
                pairs = [
                    (i.optional_vars, i.context_expr)
                    for i in node.items
                    if i.optional_vars
                ]
            elif isinstance(node, ast.For):
                pairs = [(node.target, node.iter)]
            for target, source in pairs:
                if _names(source) & variant and not _names(target) <= variant:
                    variant |= _names(target)
                    changed = True
    return variant


def _loops(tree):
    """`(loop node, targets, body nodes, iter exprs)` for each for, while and
    comprehension in `tree`."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.AsyncFor)):
            yield node, _names(node.target), node.body + node.orelse
        elif isinstance(node, ast.While):
            # No loop target: whatever the body rebinds is what changes per pass.
            body = node.body + node.orelse
            stored = {
                n.id
                for n in _inside(body)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            }
            yield node, stored, body
        elif isinstance(node, COMPS):
            targets = set().union(*(_names(g.target) for g in node.generators))
            parts = [node.elt] if hasattr(node, "elt") else [node.key, node.value]
            for g in node.generators:
                parts.extend(g.ifs)
            yield node, targets, parts


def _pattern(path, node, category, summary):
    return auditlib.finding(
        "unsure",
        path,
        node.lineno,
        category,
        summary,
        basis=READ_NOT_TIMED,
    )


def _file_pattern_rows(path, tree):
    rows, seen = [], set()
    loops = sorted(_loops(tree), key=lambda item: -item[0].lineno)  # innermost first
    for loop, targets, body in loops:
        variant = _variant_names(targets, body)
        for call in (n for n in _inside(body) if isinstance(n, ast.Call)):
            if id(call) in seen:
                continue
            name = _dotted(call.func)
            category = None
            if name in SPAWN:
                category, what = "spawn-in-loop", "starts a process"
            elif name in NETWORK or name.startswith(NETWORK_PREFIXES):
                category, what = "network-in-loop", "makes a network call"
            elif name in PARSERS:
                invariant = not any(_names(a) & variant for a in call.args)
                if invariant:
                    category, what = "repeated-parse", "parses the same input"
            if category:
                seen.add(id(call))
                rows.append(
                    _pattern(
                        path,
                        call,
                        category,
                        f"`{name}` {what} on every pass of the loop at line {loop.lineno}",
                    )
                )
        rows.extend(_quadratic(path, loop, body))
    return rows


def _quadratic(path, loop, body):
    rows = []
    if isinstance(loop, COMPS):
        first = {}
        for g in loop.generators:
            src = ast.unparse(g.iter)
            if src in first:
                rows.append(
                    _pattern(
                        path,
                        loop,
                        "quadratic-loop",
                        f"comprehension loops over `{src}` inside a loop over `{src}`",
                    )
                )
            first.setdefault(src, g)
        return rows
    if not isinstance(loop, (ast.For, ast.AsyncFor)):
        return rows
    outer = ast.unparse(loop.iter)
    grown = {
        _dotted(n.func.value)
        for n in _inside(body)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in GROWERS
    }
    for inner in (n for n in _inside(body) if isinstance(n, ast.For)):
        src = ast.unparse(inner.iter)
        if src == outer:
            rows.append(
                _pattern(
                    path,
                    inner,
                    "quadratic-loop",
                    f"loop over `{src}` inside a loop over `{src}`",
                )
            )
        elif src in grown:
            rows.append(
                _pattern(
                    path,
                    inner,
                    "quadratic-loop",
                    f"loop over `{src}` inside a loop that grows `{src}`",
                )
            )
    return rows


def pattern_rows(root):
    """Code-pattern rows over every non-test Python file under `root`, or one
    `lens-not-run` row when `root` tracks no Python. A file that cannot be
    parsed or read raises `DurationsFailed`: it is a file the lens did not
    read."""
    tracked = auditlib.tracked_source(root)
    if not any(rel.endswith(".py") for rel in tracked):
        return [
            lens_not_run(
                "code patterns", "no Python source; the lens reads Python only"
            )
        ]
    rows = []
    for rel in tracked:
        if not rel.endswith(".py") or auditlib.is_test_or_fixture(rel):
            continue
        try:
            with (Path(root) / rel).open(encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            raise DurationsFailed(f"{rel} could not be read: {exc}") from None
        rows.extend(_file_pattern_rows(rel, tree))
    return sorted(rows, key=lambda r: (r["file"], r["line"], r["category"]))


def run_audit(root, recording, now, load, fresh=True, sole=None, sole_why=None):
    """Test cost and code patterns over `root`, the recording validated first."""
    validate_recording(recording, now, load, fresh)
    rows = cost_rows(
        recording["tests"],
        root=root,
        load=max(recording["load_1min"], load),
        sole=sole,
        sole_why=sole_why,
    )
    return rows + pattern_rows(root)


# --- the recording directory: `--record` writes it, `--recording` reads it ---


RECORDER = "crap-audit"  # the audit whose suite run the test-cost lens reads
# crap-audit's preload, which instruments sources as Node loads them
HOOK = "node-coverage-hook"


def sweep_spawns(sweep):
    """The audits the sweep in directory `sweep` starts, from the driver's
    `plan.json`. A sweep with no readable plan is read as starting every
    audit, so the lens waits rather than giving up on a run that may come."""
    try:
        with (Path(sweep) / "plan.json").open(encoding="utf-8") as f:
            return set(json.load(f)["spawned"])
    except (OSError, ValueError, KeyError, TypeError):
        return {RECORDER}


def sweep_id(manifest):
    """The sweep an audit runs in: the run directory its manifest path
    (`<run>/manifests/<audit>/manifest.json`) sits three levels under."""
    return os.path.realpath(Path(manifest).parent.parent.parent)


def _write_stamp(out, stamp):
    tmp = Path(out) / (STAMP + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(stamp, f)
    tmp.replace(Path(out) / STAMP)  # a waiter never reads half a stamp


def record(
    out,
    command,
    sweep=None,
    contexts=None,
    why=None,
    clock=time.time,
    loadavg=os.getloadavg,
    run=subprocess.call,
    env=os.environ,
):
    """Run the suite `command` and stamp `out/run.json` around it: the sweep,
    start and end times, the larger of the load before and after, the exit
    code, whether crap-audit's Node hook instrumented the run (named in
    `env`'s NODE_OPTIONS or in the command), and the `junit.xml` and coverage
    data it wrote. With no command, stamp `why` there is no recording. Returns
    the command's exit code."""
    Path(out).mkdir(parents=True, exist_ok=True)
    for stale in (STAMP, JUNIT):
        if (Path(out) / stale).exists():
            (Path(out) / stale).unlink()
    hook_seen = [env.get("NODE_OPTIONS", ""), *(command or [])]
    stamp = {
        "sweep": sweep,
        "started_at": clock(),
        "instrumented": any(HOOK in part for part in hook_seen),
    }
    if not command:
        stamp.update(
            finished_at=clock(), load_1min=None, exit_code=0, junit=None, why=why
        )
        _write_stamp(out, stamp)
        return 0
    before = loadavg()[0]
    code = run(command)
    junit = Path(out) / JUNIT
    wrote = junit.is_file()
    has_contexts = bool(contexts) and Path(contexts).is_file()
    stamp.update(
        finished_at=clock(),
        load_1min=max(before, loadavg()[0]),
        exit_code=code,
        junit=JUNIT if wrote else None,
        why=None if wrote else f"the suite run wrote no {junit}",
        contexts=str(Path(os.path.normpath(contexts)).absolute())
        if has_contexts
        else None,
        contexts_why=(
            None
            if has_contexts
            else f"the suite run wrote no coverage data at {contexts}"
            if contexts
            else "the suite run recorded no per-test coverage"
        ),
    )
    _write_stamp(out, stamp)
    return code


def await_stamp(out, sweep, wait, clock=time.monotonic, sleep=time.sleep):
    """The `run.json` in `out` stamped with `sweep`, waiting up to `wait`
    seconds for it to appear; None when it never does."""
    deadline = clock() + wait
    path = Path(out) / STAMP
    while True:
        try:
            with path.open(encoding="utf-8") as f:
                stamp = json.load(f)
        except FileNotFoundError:
            stamp = None
        except (OSError, ValueError) as exc:
            raise DurationsFailed(f"{path} could not be read: {exc}") from None
        if isinstance(stamp, dict) and stamp.get("sweep") == sweep:
            return stamp
        left = deadline - clock()
        if left <= 0:
            return None
        sleep(min(POLL_SECONDS, left))


def read_recording(
    out, root, sweep, wait, now, load, clock=time.monotonic, sleep=time.sleep
):
    """Test-cost rows from the recording directory `out`, or the one
    `lens-not-run` row saying why there is no timing."""
    if sweep is not None and RECORDER not in sweep_spawns(sweep):
        return [
            lens_not_run(
                "test cost", f"{RECORDER} is not in this sweep: no suite run to read"
            ),
            *pattern_rows(root),
        ]
    stamp = await_stamp(out, sweep, wait, clock, sleep)
    if stamp is None:
        if sweep is None:
            raise DurationsFailed(f"{out} holds no {STAMP} from a run outside a sweep")
        return [
            lens_not_run(
                "test cost",
                f"no recording of this sweep appeared in {out} within {wait:g} s",
            ),
            *pattern_rows(root),
        ]
    if stamp.get("exit_code") != 0:
        raise DurationsFailed(
            f"the recorded suite exited {stamp.get('exit_code')}: a failed run is not a timing"
        )
    if stamp.get("instrumented"):
        return [
            lens_not_run(
                "test cost",
                f"the recorded suite ran instrumented ({HOOK}): its durations "
                "are inflated, not a timing",
            ),
            *pattern_rows(root),
        ]
    if not stamp.get("junit"):
        return [
            lens_not_run("test cost", stamp.get("why") or "no junit recorded"),
            *pattern_rows(root),
        ]
    started = stamp.get("started_at")
    junit_path = Path(out) / stamp["junit"]
    junit = str(junit_path)
    try:
        written = junit_path.stat().st_mtime
    except OSError as exc:
        raise DurationsFailed(f"{junit} could not be read: {exc}") from None
    if not _is_number(started) or written < started - 1:
        raise DurationsFailed(f"{junit} predates the run {STAMP} stamps")
    tests = parse_junit(junit, set(auditlib.tracked_source(root)))
    recording = {
        "measured_at": stamp.get("finished_at"),
        "load_1min": stamp.get("load_1min"),
        "tests": tests,
    }
    if stamp.get("contexts"):
        sole, why = context_sole_covers(stamp["contexts"], root, tests)
    else:
        why = stamp.get("contexts_why") or "the suite run recorded no per-test coverage"
        sole, why = {t["test"]: None for t in tests}, {t["test"]: why for t in tests}
    return run_audit(
        root, recording, now, load, fresh=sweep is None, sole=sole, sole_why=why
    )


# --- tool latency and shipped runtime ---


def repo_name(root):
    """The repo's name from its origin remote, which a sweep's `checkout`
    worktree shares; the directory's basename when there is no GitHub origin."""
    try:
        slug = shellcmd.origin_slug(root)
    except shellcmd.CmdError:
        slug = None
    return slug.split("/", 1)[1] if slug else Path(root).name


def time_command(command, runs, clock, run):
    """`runs` wall-clock seconds of `run(command)`, each measured by `clock`.
    A non-zero exit is a failed audit, not a timing."""
    seconds = []
    for _ in range(runs):
        start = clock()
        code = run(command)
        end = clock()
        if code != 0:
            raise DurationsFailed(f"`{command}` exited {code}, not timed")
        seconds.append(end - start)
    return seconds


def tool_rows(tools, runs, clock, run, load):
    """One `tool-latency` row per tool in `tools` (`{tool, file, command}`), with
    the median and worst of `runs` timed runs. No tool or no run is a lens
    that measured nothing: it raises."""
    if not isinstance(tools, list) or not all(
        isinstance(t, dict)
        and all(isinstance(t.get(k), str) and t[k] for k in ("tool", "file", "command"))
        for t in tools
    ):
        raise DurationsFailed("tool spec is not a list of {tool, file, command}")
    if not tools:
        raise DurationsFailed("tool spec lists no tool: nothing to time")
    if runs < 1:
        raise DurationsFailed(f"{runs} runs per tool: nothing timed")
    rows = []
    for t in tools:
        seconds = time_command(t["command"], runs, clock, run)
        median, worst = statistics.median(seconds), max(seconds)
        rows.append(
            auditlib.finding(
                "unsure",
                t["file"],
                1,
                "tool-latency",
                f"{t['tool']}: median {median:g} s, worst {worst:g} s over {len(seconds)} runs",
                tool=t["tool"],
                runs=len(seconds),
                median=round(median, 4),
                worst=round(worst, 4),
                load_1min=load,
                max_load=MAX_LOAD,
            )
        )
    return rows


def run_timing_script_in(root):
    """A runner for `runtime_rows`: run the script's argv in `root`, read the
    `{metric: seconds}` JSON it prints. Anything else is a failed audit."""

    def run(argv):
        try:
            proc = subprocess.run(
                argv, cwd=root, capture_output=True, text=True, timeout=600
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DurationsFailed(f"timing script {argv} did not run: {exc}") from None
        if proc.returncode != 0:
            raise DurationsFailed(f"timing script {argv} exited {proc.returncode}")
        try:
            measured = json.loads(proc.stdout)
        except ValueError:
            measured = None
        if not isinstance(measured, dict):
            raise DurationsFailed(f"timing script {argv} did not print a JSON object")
        return measured

    return run


def runtime_rows(root, repo, run, load=None):
    """The shipped-runtime lens for repo `repo`: `[]` when it ships nothing; one
    `no-timing-script` row when the baseline file or its script is missing;
    else a `shipped-runtime` row per metric both baselined and measured now.
    A script that measures none of the baseline's metrics raises."""
    if repo not in SHIPPING_REPOS:
        return []
    path = Path(root) / BASELINE_FILE
    try:
        with path.open(encoding="utf-8") as f:
            baseline = json.load(f)
    except FileNotFoundError:
        baseline = None
    except (OSError, ValueError) as exc:
        raise DurationsFailed(f"{BASELINE_FILE} could not be read: {exc}") from None
    script = baseline.get("script") if isinstance(baseline, dict) else None
    if not isinstance(script, str) or not script.strip():
        return [
            auditlib.finding(
                "unsure",
                BASELINE_FILE,
                1,
                "no-timing-script",
                f"{repo} has no timing script: no `{BASELINE_FILE}` naming one",
            )
        ]
    metrics = baseline.get("metrics")
    if not isinstance(metrics, dict) or not all(
        _is_number(v) and v > 0 for v in metrics.values()
    ):
        raise DurationsFailed(f"{BASELINE_FILE} `metrics` is not {{name: seconds > 0}}")
    measured = run(shlex.split(script))
    rows = []
    for name, base in metrics.items():
        now = measured.get(name)
        if not _is_number(now) or now < 0:
            continue
        ratio = round(now / base, 3)
        rows.append(
            auditlib.finding(
                "unsure",
                BASELINE_FILE,
                1,
                "shipped-runtime",
                f"{name}: {now:g} s against a baseline of {base:g} s ({ratio:g}x)",
                metric=name,
                baseline=base,
                seconds=now,
                ratio=ratio,
                load_1min=load,
                max_load=MAX_LOAD,
            )
        )
    if not rows:
        raise DurationsFailed(
            f"timing script `{script}` measured none of {sorted(metrics)}"
        )
    return rows


# --- the CLI ---


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"audit.py: {message}", file=sys.stderr)
        sys.exit(1)  # a usage error


def _positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} is not a positive count")
    return value


def _parser():
    p = _Parser(prog="audit.py", description="performance pass one")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-load", action="store_true", help="refuse above MAX_LOAD")
    mode.add_argument("--run", metavar="REPO", help="test cost and code patterns")
    mode.add_argument("--time", metavar="REPO", help="tool latency and shipped runtime")
    mode.add_argument(
        "--record", metavar="DIR", help="run a suite and stamp DIR/run.json"
    )
    src = p.add_mutually_exclusive_group()
    src.add_argument("--durations", metavar="JSON", help="a durations recording")
    src.add_argument(
        "--recording", metavar="DIR", help="a directory `--record` stamped"
    )
    src.add_argument(
        "--no-recording", metavar="WHY", help="no recording exists: say why"
    )
    p.add_argument(
        "--sweep", metavar="MANIFEST", help="this audit's sweep manifest path"
    )
    p.add_argument(
        "--wait",
        type=float,
        help=f"seconds to wait for --recording (default {WAIT_SECONDS} with --sweep, else 0)",
    )
    p.add_argument(
        "--contexts", metavar="DATA", help="coverage data --record's suite writes"
    )
    p.add_argument("--why", help="--record with no command: why there is no recording")
    p.add_argument("--tools", metavar="JSON", help="the tool spec for --time")
    p.add_argument("--runs", type=_positive_int, default=RUNS)
    p.add_argument("--repo-name", help="override the name read from the origin remote")
    p.add_argument("command", nargs=argparse.REMAINDER, help="-- the suite command")
    return p


def _refuse_above_limit(load):
    try:
        check_load(load)
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)


def _print(rows):
    for row in rows:
        print(json.dumps(row))


def time_main(args):
    """The tool-latency and shipped-runtime lenses, load-checked first."""
    load = os.getloadavg()[0]
    _refuse_above_limit(load)
    root = os.path.realpath(args.time)
    repo = args.repo_name or repo_name(root)
    try:
        rows = []
        if args.tools:
            with Path(args.tools).open(encoding="utf-8") as f:
                tools = json.load(f)
            rows += tool_rows(
                tools,
                args.runs,
                time.perf_counter,
                lambda cmd: (
                    subprocess.run(
                        shlex.split(cmd), cwd=root, capture_output=True
                    ).returncode
                ),
                load,
            )
        rows += runtime_rows(root, repo, run_timing_script_in(root), load)
        if not rows:
            raise DurationsFailed(
                f"nothing measured: no --tools, and {repo} is not a shipping repo"
            )
    except (DurationsFailed, OSError, ValueError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    _print(rows)


def run_main(args, p):
    root = os.path.realpath(args.run)
    now, load = time.time(), os.getloadavg()[0]
    sweep = sweep_id(args.sweep) if args.sweep else None
    try:
        if args.durations:
            with Path(args.durations).open(encoding="utf-8") as f:
                rows = run_audit(root, json.load(f), now, load)
        elif args.recording:
            wait = args.wait if args.wait is not None else WAIT_SECONDS if sweep else 0
            rows = read_recording(args.recording, root, sweep, wait, now, load)
        elif args.no_recording:
            rows = [lens_not_run("test cost", args.no_recording), *pattern_rows(root)]
        else:
            p.error("--run needs --durations, --recording or --no-recording")
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)
    except (DurationsFailed, OSError, ValueError, RuntimeError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    if not any(r["category"] == "slow-test" for r in rows) and not any(
        r["category"] == "lens-not-run" and r["extra"]["lens"] == "test cost"
        for r in rows
    ):
        print("performance: test cost: measured, none over the floor", file=sys.stderr)
    _print(rows)


def main(argv):
    p = _parser()
    args = p.parse_args(argv[1:])
    if args.command[:1] == ["--"]:
        args.command = args.command[1:]
    if args.check_load:
        load = os.getloadavg()[0]
        print(f"load_1min={load:.2f} max={MAX_LOAD:g}")
        _refuse_above_limit(load)
    elif args.time:
        time_main(args)
    elif args.run:
        run_main(args, p)
    else:
        if not args.command and not (args.why and args.sweep):
            p.error("--record needs `-- <suite command>`, or --sweep and --why")
        sweep = sweep_id(args.sweep) if args.sweep else None
        sys.exit(record(args.record, args.command, sweep, args.contexts, args.why))


if __name__ == "__main__":
    main(sys.argv)
