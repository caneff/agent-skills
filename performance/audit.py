#!/usr/bin/env python3
"""Pass one of performance: a recorded test run and the source in, findings
rows out. Two lenses.

**Test cost.** A durations recording (JSON, or a JUnit XML turned into one by
`parse_junit`) ranks the slowest tests and the slowest suites (a suite is a
test file). Each row names the test, its seconds, and the units it is the only
test to cover, when the recording carries a per-test coverage map. This module
never times anything: it reads a recording, takes `now` and `load` as
arguments, and a test that has no `seconds` number emits no finding
(measurement rule, spec #2012 Q3). A recording must be fresh (`MAX_AGE`
seconds before `now`), must carry the 1-minute load it was taken under, and is
refused above `MAX_LOAD`: timings from a loaded box say little about the test.

**Code patterns.** Python source is read, not run: a process spawn or a network
call inside a loop, a loop-invariant parse, a loop over the same collection
inside a loop over it (or one that the outer loop grows). Every such row is
`basis: "read, not timed"`.

**Tool latency** and **shipped runtime** run under `--time`, never from a
recording: `time_command` takes the clock and the runner as arguments (a test
stubs both), repeats a command, and `tool_rows` reports median and worst per
tool. `runtime_rows` reads the repo's `perf-baseline.json` and runs the timing
script it names; a finding is a measured number against the baseline's. A
shipping repo with no such file or script gets one `no-timing-script` finding
and nothing else from the lens. A lens that measured nothing emits no finding,
and a command that fails raises `DurationsFailed`. Both lenses refuse above
`MAX_LOAD` before timing anything.

Every row is `bucket: unsure`; the judgment pass (SKILL.md) assigns the
bucket. An input that cannot be read raises `DurationsFailed`, never an empty
list (defect class 1).
"""

import ast
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness")
)
import auditlib

MAX_LOAD = 24.0  # the machine-load rule's ceiling (flow/claude/MACHINE-LOAD.md)
MAX_AGE = 3600  # seconds between the recording and this run
MIN_TEST_SECONDS = 1.0
MIN_SUITE_SECONDS = 5.0
TOP = 20
READ_NOT_TIMED = "read, not timed"


class DurationsFailed(RuntimeError):
    """The recording could not be read, or is not a measurement of this run."""


class LoadTooHigh(RuntimeError):
    """The box was busier than the limit, so timings above it are not reported."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_load(load, max_load=MAX_LOAD):
    """Return `load`, or raise `LoadTooHigh` when it is above `max_load`."""
    if load > max_load:
        raise LoadTooHigh(f"load {load:.1f} is above the limit {max_load:g}")
    return load


def validate_recording(recording, now, load, max_load=MAX_LOAD, max_age=MAX_AGE):
    """Check a recording is a fresh, loaded-enough measurement of this run."""
    if not isinstance(recording, dict) or not isinstance(recording.get("tests"), list):
        raise DurationsFailed("durations recording has no `tests` list")
    for key in ("measured_at", "load_1min"):
        if not _is_number(recording.get(key)):
            raise DurationsFailed(f"durations recording has no numeric `{key}`")
    age = now - recording["measured_at"]
    if age < 0 or age > max_age:
        raise DurationsFailed(
            f"durations recording is {age:.0f} s old: not from this run "
            f"(limit {max_age} s)"
        )
    check_load(recording["load_1min"], max_load)
    check_load(load, max_load)


def parse_junit(path, files):
    """The `tests` list of a recording from a JUnit XML: `{test, file,
    seconds}` per testcase. `files` is the set of repo-relative paths a
    classname may name (`tests.test_app` -> `tests/test_app.py`)."""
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
        tests.append({"test": f"{file}::{name}", "file": file, "seconds": seconds})
    if not tests:
        raise DurationsFailed(f"junit file {path} has no testcase")
    return tests


def _def_line(root, file, test):
    """The line of `def <test name>` in `file`, else 1."""
    name = re.split(r"::", test)[-1].split("[")[0]
    try:
        with open(os.path.join(root, file), encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                if re.match(rf"\s*(?:async\s+)?def\s+{re.escape(name)}\b", line):
                    return lineno
    except (OSError, UnicodeDecodeError, TypeError):
        pass
    return 1


def _sole_covers(measured_all):
    """`test id -> units only it covers`, or None per test when the recording
    has no coverage map for every test (a partial map proves nothing)."""
    if not all(isinstance(t.get("covers"), list) for t in measured_all):
        return {t["test"]: None for t in measured_all}
    owners = {}
    for t in measured_all:
        for unit in t["covers"]:
            owners.setdefault(unit, []).append(t["test"])
    return {
        t["test"]: [u for u in t["covers"] if owners[u] == [t["test"]]]
        for t in measured_all
    }


def cost_rows(
    tests,
    root=None,
    load=None,
    max_load=MAX_LOAD,
    min_seconds=MIN_TEST_SECONDS,
    min_suite_seconds=MIN_SUITE_SECONDS,
    top=TOP,
):
    """`slow-test` and `slow-suite` rows from a recording's `tests`. A test
    whose `seconds` is not a non-negative number is not measured and gets no
    row; the coverage map is judged over every test, measured or not."""
    sole = _sole_covers([t for t in tests if isinstance(t, dict) and "test" in t])
    measured = [
        t
        for t in tests
        if isinstance(t, dict)
        and _is_number(t.get("seconds"))
        and t["seconds"] >= 0
        and "test" in t
    ]
    measured.sort(key=lambda t: -t["seconds"])
    ran = {"load_1min": load, "max_load": float(max_load)}
    rows = []
    for rank, t in enumerate(measured, 1):
        if t["seconds"] < min_seconds or rank > top:
            break
        file = t.get("file", "")
        covers = sole[t["test"]]
        rows.append(
            auditlib.finding(
                "unsure",
                file,
                _def_line(root, file, t["test"]) if root else 1,
                "slow-test",
                f"{t['test']} took {t['seconds']:g} s (rank {rank} of {len(measured)})",
                test=t["test"],
                seconds=t["seconds"],
                rank=rank,
                sole_covers=covers,
                **ran,
            )
        )
    totals = {}
    for t in measured:
        totals[t.get("file", "")] = totals.get(t.get("file", ""), 0.0) + t["seconds"]
    for file, total in sorted(totals.items(), key=lambda kv: -kv[1]):
        if total >= min_suite_seconds:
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
    """Code-pattern rows over every non-test Python file under `root`. A file
    that cannot be parsed or read raises `DurationsFailed`: it is a file the
    lens did not read."""
    rows = []
    for rel in auditlib.tracked_source(root):
        if not rel.endswith(".py") or auditlib.is_test_or_fixture(rel):
            continue
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            raise DurationsFailed(f"{rel} could not be read: {exc}") from None
        rows.extend(_file_pattern_rows(rel, tree))
    return sorted(rows, key=lambda r: (r["file"], r["line"], r["category"]))


def run_audit(root, recording, now, load, max_load=MAX_LOAD, max_age=MAX_AGE, **kw):
    """Both lenses over `root`, the recording validated first."""
    validate_recording(recording, now, load, max_load, max_age)
    rows = cost_rows(
        recording["tests"],
        root=root,
        load=max(recording["load_1min"], load),
        max_load=max_load,
        **kw,
    )
    return rows + pattern_rows(root)


def _flag(argv, name, cast=float, default=None):
    if name not in argv:
        return default
    try:
        return cast(argv[argv.index(name) + 1])
    except (IndexError, ValueError):
        raise SystemExit(f"performance: {name} needs a value") from None


SHIPPING_REPOS = {
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
}
BASELINE_FILE = "perf-baseline.json"
RUNS = 5


def time_command(command, runs, clock, run):
    """`runs` wall-clock seconds of `run(command)`, each measured by `clock`.
    A non-zero exit is a failed audit, not a timing."""
    seconds = []
    for _ in range(runs):
        start = clock()
        code = run(command)
        end = clock()
        if code != 0:
            raise DurationsFailed(f"`{command}` exited with exit {code}, not timed")
        seconds.append(end - start)
    return seconds


def tool_rows(tools, runs, clock, run, load, max_load=MAX_LOAD):
    """One `tool-latency` row per tool in `tools` (`{tool, file, command}`), with
    the median and worst of `runs` timed runs. No runs, no row."""
    if not isinstance(tools, list) or not all(
        isinstance(t, dict)
        and all(isinstance(t.get(k), str) and t[k] for k in ("tool", "file", "command"))
        for t in tools
    ):
        raise DurationsFailed("tool spec is not a list of {tool, file, command}")
    rows = []
    for t in tools:
        seconds = time_command(t["command"], runs, clock, run)
        if not seconds:
            continue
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
                max_load=float(max_load),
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
            raise DurationsFailed(
                f"timing script {argv} did not print a JSON object"
            ) from None
        if not isinstance(measured, dict):
            raise DurationsFailed(f"timing script {argv} did not print a JSON object")
        return measured

    return run


def runtime_rows(root, repo, run, load=None, max_load=MAX_LOAD):
    """The shipped-runtime lens for repo `repo`: `[]` when it ships nothing; one
    `no-timing-script` row when the baseline file or its script is missing;
    else a `shipped-runtime` row per metric both baselined and measured now."""
    if repo not in SHIPPING_REPOS:
        return []
    path = os.path.join(root, BASELINE_FILE)
    try:
        with open(path, encoding="utf-8") as f:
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
                max_load=float(max_load),
            )
        )
    return rows


def time_main(argv):
    """`--time <repo> [--tools <spec.json>] [--runs N] [--repo-name X]`: the
    tool-latency and shipped-runtime lenses, load-checked before any timing."""
    max_load = _flag(argv, "--max-load", default=MAX_LOAD)
    load = os.getloadavg()[0]
    try:
        check_load(load, max_load)
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)
    root = os.path.realpath(argv[2])
    repo = _flag(argv, "--repo-name", str, os.path.basename(root))
    try:
        rows = []
        if "--tools" in argv:
            with open(_flag(argv, "--tools", str), encoding="utf-8") as f:
                tools = json.load(f)
            rows += tool_rows(
                tools,
                _flag(argv, "--runs", int, RUNS),
                time.perf_counter,
                lambda cmd: (
                    subprocess.run(
                        shlex.split(cmd), cwd=root, capture_output=True
                    ).returncode
                ),
                load,
                max_load,
            )
        rows += runtime_rows(root, repo, run_timing_script_in(root), load, max_load)
    except (DurationsFailed, OSError, ValueError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    if not rows:
        print("performance: time: nothing measured", file=sys.stderr)
    for row in rows:
        print(json.dumps(row))


def main(argv):
    if argv[1:2] == ["--time"] and len(argv) >= 3:
        time_main(argv)
        return
    max_load = _flag(argv, "--max-load", default=MAX_LOAD)
    if argv[1:2] == ["--check-load"]:
        load = os.getloadavg()[0]
        print(f"load_1min={load:.2f} max={max_load:g}")
        try:
            check_load(load, max_load)
        except LoadTooHigh as exc:
            print(f"performance: refused: {exc}", file=sys.stderr)
            sys.exit(3)
        return
    if argv[1:2] != ["--run"] or len(argv) < 5:
        print(
            "usage: audit.py --check-load | audit.py --run <repo> "
            "(--durations <json> | --junit <xml> [--load <1min>]) | "
            "audit.py --time <repo> [--tools <json>] [--runs N] [--repo-name X]",
            file=sys.stderr,
        )
        sys.exit(1)
    root = os.path.realpath(argv[2])
    now, load = time.time(), os.getloadavg()[0]
    try:
        if "--durations" in argv:
            with open(_flag(argv, "--durations", str), encoding="utf-8") as f:
                recording = json.load(f)
        else:
            xml = _flag(argv, "--junit", str)
            recording = {
                "measured_at": os.path.getmtime(xml),
                "load_1min": _flag(argv, "--load", default=load),
                "tests": parse_junit(xml, set(auditlib.tracked_source(root))),
            }
        rows = run_audit(
            root,
            recording,
            now,
            load,
            max_load=max_load,
            max_age=_flag(argv, "--max-age", default=MAX_AGE),
            top=_flag(argv, "--top", int, TOP),
            min_seconds=_flag(argv, "--min-seconds", default=MIN_TEST_SECONDS),
        )
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)
    except (DurationsFailed, OSError, ValueError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    if not any(r["category"].startswith("slow-") for r in rows):
        print(
            "performance: test cost: no measured test over the floor", file=sys.stderr
        )
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
