"""The test-cost lens: a recording's tests in, `slow-test` and `slow-suite`
rows out. `run_audit` adds the code-pattern rows from `perf_patterns`."""

import collections
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

from perf_base import (
    MAX_LOAD,
    DurationsFailed,
    auditlib,
    check_load,
    is_number,
)
from perf_patterns import pattern_rows

MAX_AGE = 3600  # seconds: how old a recording made outside a sweep may be
MIN_TEST_SECONDS = 1.0
MIN_SUITE_SECONDS = 5.0
TOP = 20


def validate_recording(recording, now, load, fresh=True):
    """Check a recording carries a load under the limit and, when `fresh`,
    was measured within `MAX_AGE` of `now`."""
    if not isinstance(recording, dict) or not isinstance(recording.get("tests"), list):
        raise DurationsFailed("durations recording has no `tests` list")
    if not is_number(recording.get("load_1min")):
        raise DurationsFailed(
            "recording has no numeric `load_1min`: refused, never filled "
            "with the current load"
        )
    if fresh:
        if not is_number(recording.get("measured_at")):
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
    measured = [t for t in tests if is_number(t.get("seconds")) and t["seconds"] >= 0]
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
