"""The per-sweep numbers (#2081): a few size and speed figures each sweep
records, and how each changed since the last stored sweep of the repo.

Report only: nothing is gated on them. A number whose source did not run is
`{"missing": why}`, never 0, and a change is never computed from a missing
side (`AGENTS.md` § Recurring defect classes, class 1). A test count that
skipped a kind of test file it cannot read is `{"partial": n, "uncounted":
{kind: files}}`, never shown as the full count.

`gather` reads one swept checkout and its collection; `document` adds the
last stored sweep's numbers; `rows` is the one rendering both the sweep index
and the audit record print. The document is stored as `sweep-numbers.json`
in the collection, so it travels into the stored sweep.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "harness"))
# The `## End-to-end seam` reader, imported as `selector_check.py` imports
# it: a second copy of the grammar is a second place for its bugs.
sys.path.insert(0, os.path.join(_HERE, os.pardir, "implement"))
import auditlib
import findings_log
import stored_sweeps
from procs import scrubbed_env
from selector_check import command_of, declaration


def _performance_audit():
    """`performance/audit.py`, the one home of the load limit a timing is
    refused above. Loaded by path: every audit's module is `audit.py`."""
    path = os.path.join(_HERE, os.pardir, "performance", "audit.py")
    spec = importlib.util.spec_from_file_location("performance_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


performance = _performance_audit()

FILE = "sweep-numbers.json"
SEAM_TIMEOUT_S = 3600
CRAP_TOP = 10
NO_SEAM_ENV = "SWEEP_NO_SEAM"  # =1: the sweep does not run the repo's full seam

LANGUAGES = {
    ".py": "Python",
    ".js": "JavaScript",
    ".cjs": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".sh": "Shell",
    ".bash": "Shell",
    ".rs": "Rust",
    ".go": "Go",
    ".md": "Markdown",
    ".html": "HTML",
    ".css": "CSS",
    ".json": "JSON",
    ".yml": "YAML",
    ".yaml": "YAML",
}
# The test files this counts, and what one test in each looks like. A `.rs`
# file counts its `#[test]` functions, wherever cargo keeps them.
_COUNTED = (
    (
        re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$"),
        re.compile(r"^\s*(async\s+)?def test_", re.M),
    ),
    (
        re.compile(r"\.(test|spec)\.(js|cjs|mjs|ts|tsx)$"),
        re.compile(r"^\s*(it|test)(\.\w+)?\s*\(", re.M),
    ),
    (re.compile(r"_test\.go$"), re.compile(r"^func Test\w*\(", re.M)),
    (re.compile(r"\.bats$"), re.compile(r"^@test\s", re.M)),
    (re.compile(r"\.rs$"), re.compile(r"^\s*#\[(\w+::)*test\]", re.M)),
)
# Any other source file named like a test (`*.test.sh`, `test_*.rb`): a kind
# a runner selects that this cannot count, so the count is partial.
_TEST_NAME = re.compile(r"(^test_.*|[._](test|spec)s?\.[^.]+)$")
_SOURCE = tuple(s for suffixes in auditlib.LANGUAGES.values() for s in suffixes)


def missing(why):
    return {"missing": why}


def is_missing(value):
    return isinstance(value, dict) and "missing" in value


def is_partial(value):
    return isinstance(value, dict) and "partial" in value


def _text(checkout, path):
    """The file's text, or None for a file that is binary, unreadable or not
    a regular file."""
    full = os.path.join(checkout, path)
    if not os.path.isfile(full) or os.path.islink(full):
        return None
    try:
        data = Path(full).read_bytes()
    except OSError:
        return None
    return None if b"\0" in data else data.decode("utf-8", "replace")


def lines_by_language(checkout, tracked):
    """{language: lines} over the tracked files, `Other` for an extension not
    listed."""
    counts = {}
    for path in tracked:
        text = _text(checkout, path)
        if text is None:
            continue
        lang = LANGUAGES.get(os.path.splitext(path)[1].lower(), "Other")
        counts[lang] = counts.get(lang, 0) + len(text.splitlines())
    return counts


def _uncounted_kind(path):
    """`test_*.rb` or `*.test.sh` for a source file named like a test of a
    kind `_COUNTED` does not read, else None."""
    name = path.rsplit("/", 1)[-1]
    match = _TEST_NAME.search(name)
    if not match or not name.endswith(_SOURCE):
        return None
    if name.startswith("test_"):
        return "test_*" + os.path.splitext(name)[1]
    return "*" + match.group(0)


def count_tests(checkout, tracked):
    """The tests in the test files `_COUNTED` reads. A tracked file named
    like a test of any other kind makes the count partial; a repo with no
    test this counts is missing, not 0: the runner may be one this does not
    read."""
    total, seen, uncounted = 0, False, {}
    for path in tracked:
        pattern = next((t for f, t in _COUNTED if f.search(path)), None)
        if pattern is None:
            kind = _uncounted_kind(path)
            if kind:
                uncounted[kind] = uncounted.get(kind, 0) + 1
            continue
        text = _text(checkout, path)
        found = len(pattern.findall(text)) if text is not None else 0
        total += found
        seen = seen or bool(found) or not path.endswith(".rs")
    if not seen:
        return missing(
            "no test file of a counted kind (Python test_*/*_test.py, JS/TS "
            "*.test.*/*.spec.*, Go *_test.go, *.bats, Rust #[test])"
            + (f"; not counted: {_kinds(uncounted)}" if uncounted else "")
        )
    return {"partial": total, "uncounted": uncounted} if uncounted else total


def _kinds(uncounted):
    return ", ".join(f"{n} {kind}" for kind, n in sorted(uncounted.items()))


def declared_seam(checkout):
    """The command the `**Seam**` line of AGENTS.md § End-to-end seam names,
    or None."""
    try:
        text = Path(checkout, "AGENTS.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    seam = (declaration(text) or {}).get("seam")
    return command_of(seam) if seam else None


def _run_shell(cmd, cwd, timeout):
    return subprocess.run(
        cmd,
        shell=True,
        cwd=cwd,
        capture_output=True,
        timeout=timeout,
        env=scrubbed_env(),
    ).returncode


def _load_1min():
    return os.getloadavg()[0]


def seam_seconds(
    checkout, timed=True, run=_run_shell, clock=time.monotonic, load=_load_1min
):
    """`(seconds, load)`: the seconds the repo's declared full seam takes
    and the 1-minute load it ran under. The seconds are missing when the
    sweep is not a full default one (`timed` off), no seam is declared, it
    is switched off, the load is above performance's limit, or the run timed
    out or went red (a failing run's time is not the seam's). The load is
    None when it was never read."""
    if not timed:
        return missing(
            "timed only on a default full sweep, not --only or --short"
        ), None
    cmd = declared_seam(checkout)
    if cmd is None:
        return missing("the repo declares no seam"), None
    if os.environ.get(NO_SEAM_ENV) == "1":
        return missing(f"{NO_SEAM_ENV}=1"), None
    try:
        under = performance.check_load(load())
    except OSError as e:
        return missing(f"the 1-minute load could not be read ({e})"), None
    except performance.LoadTooHigh as e:
        return missing(f"not timed: {e}"), None
    start = clock()
    try:
        code = run(cmd, checkout, SEAM_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return missing(f"the seam `{cmd}` passed {SEAM_TIMEOUT_S} s"), under
    except OSError as e:
        return missing(f"the seam `{cmd}` did not start ({e})"), under
    elapsed = clock() - start
    if code != 0:
        return missing(f"the seam `{cmd}` exited {code}"), under
    return round(elapsed, 1), under


def clone_percent(manifests_dir, ran):
    """The percentage `duplication` put in its manifest's
    `numbers.clone_percent`."""
    if "duplication" not in ran:
        return missing("duplication did not run this sweep")
    path = os.path.join(manifests_dir, "duplication", "manifest.json")
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))["numbers"][
            "clone_percent"
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return missing("duplication's manifest carries no numbers.clone_percent")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return missing(f"duplication's clone_percent is {value!r}, not a number")
    return value


def worst_crap(collection, ran):
    """The ten highest CRAP scores in crap-audit's findings log, as
    `[{"name", "file", "line", "crap"}]` (an empty list: nothing scored at or
    above the audit's floor). A row without a numeric `extra.crap` makes the
    whole number missing."""
    if "crap-audit" not in ran:
        return missing("crap-audit did not run this sweep")
    path = os.path.join(collection, "crap-audit", "findings.jsonl")
    try:
        log = findings_log.read(path)
    except OSError:
        return missing("crap-audit wrote no findings.jsonl")
    scored = []
    for row in log.rows:
        crap = (row.get("extra") or {}).get("crap")
        if isinstance(crap, bool) or not isinstance(crap, (int, float)):
            where = f"{row.get('file', '?')}:{row.get('line', '?')}"
            return missing(
                f"a crap-audit finding row carries no numeric extra.crap ({where})"
            )
        name = (
            str(row.get("summary", "")).split(" scores CRAP", 1)[0]
            or f"{row.get('file')}:{row.get('line')}"
        )
        scored.append(
            {
                "name": name,
                "file": row.get("file"),
                "line": row.get("line"),
                "crap": crap,
            }
        )
    if log.corrupt:
        return missing(
            f"crap-audit's findings.jsonl has {len(log.corrupt)} unreadable line(s)"
        )
    scored.sort(key=lambda r: r["crap"], reverse=True)
    return scored[:CRAP_TOP]


def gather(checkout, collection, manifests_dir, ran, time_seam):
    """The numbers of one sweep. `ran` is the audits that ran this sweep and
    did not fail; `time_seam` is True only on a default full sweep."""
    try:
        tracked = auditlib.tracked_source(checkout)
    except RuntimeError as e:
        lines = tests = missing(str(e))
    else:
        lines = lines_by_language(checkout, tracked)
        tests = count_tests(checkout, tracked)
    seconds, load = seam_seconds(checkout, time_seam)
    return {
        "lines": lines,
        "tests": tests,
        "seam_seconds": seconds,
        "seam_load": load,
        "clone_percent": clone_percent(manifests_dir, ran),
        "worst_crap": worst_crap(collection, ran),
    }


def read_numbers(sweep_collection):
    """(document, None) from a stored collection's numbers file, or (None,
    why)."""
    path = os.path.join(sweep_collection, FILE)
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        doc["numbers"]["tests"]
    except OSError:
        return None, "no sweep-numbers.json (a sweep from before they were recorded)"
    except (ValueError, KeyError, TypeError):
        return None, f"{path} unreadable"
    return doc, None


def previous_of(name, sweep_id):
    """What the last stored sweep of repo `name` before `sweep_id` left: None
    when there is none (no change column), else `{"sweep", "numbers"}` or
    `{"sweep", "why"}` when that sweep recorded none to read."""
    earlier = [
        d for d in stored_sweeps.repo_sweep_dirs(name) if os.path.basename(d) < sweep_id
    ]
    if not earlier:
        return None
    last = earlier[-1]
    doc, why = read_numbers(os.path.join(last, "collection"))
    return {
        "sweep": os.path.basename(last),
        **({"numbers": doc["numbers"]} if doc else {"why": why}),
    }


def document(numbers, name=None, sweep_id=None):
    """The stored document: `numbers` and the earlier sweep's (None for a
    sweep whose repo name and id are unknown, as a standalone sweep's)."""
    return {
        "numbers": numbers,
        "previous": previous_of(name, sweep_id) if name and sweep_id else None,
    }


def write(collection, doc):
    stored_sweeps.write_json(os.path.join(collection, FILE), doc)


def _num(value, unit):
    return f"{value:g}{unit}" if isinstance(value, float) else f"{value}{unit}"


def _value_text(value, unit=""):
    return f"missing: {value['missing']}" if is_missing(value) else _num(value, unit)


def _tests_text(value):
    if is_partial(value):
        return (
            f"{value['partial']} (partial; not counted: {_kinds(value['uncounted'])})"
        )
    return _value_text(value)


def _change(now, before, unit=""):
    if is_missing(now):
        return "not comparable: missing now"
    if before is None or is_missing(before):
        return "not comparable: missing in the last sweep"
    delta = (
        round(now - before, 1)
        if isinstance(now, float) or isinstance(before, float)
        else now - before
    )
    return "no change" if delta == 0 else f"{delta:+g}{unit}"


def _tests_change(now, before):
    """A partial count compares only with a partial one: against a full count
    the difference is the kinds counted, not the tests."""
    if is_missing(now) or before is None or is_missing(before):
        return _change(now, before)
    if is_partial(now) != is_partial(before):
        side = "now" if is_partial(now) else "in the last sweep"
        return f"not comparable: a partial count {side}"
    if is_partial(now):
        return _change(now["partial"], before["partial"])
    return _change(now, before)


def rows(doc):
    """[(label, value text, change text or None)]: one row per number (one
    per language for lines). The change is None for every row when there is
    no earlier stored sweep."""
    nums, prev = doc["numbers"], doc.get("previous")

    def change(fn):
        if prev is None:
            return None
        if "numbers" not in prev:
            return f"not comparable: {prev['why']}"
        return fn(prev["numbers"])

    out = []
    if is_missing(nums["lines"]):
        out.append(
            (
                "Tracked lines",
                f"missing: {nums['lines']['missing']}",
                change(lambda p: "not comparable: missing now"),
            )
        )
    else:
        old = (
            {}
            if prev is None
            or "numbers" not in prev
            or is_missing(prev["numbers"]["lines"])
            else prev["numbers"]["lines"]
        )
        langs = sorted(
            set(nums["lines"]) | set(old), key=lambda k: (-nums["lines"].get(k, 0), k)
        )
        total = sum(nums["lines"].values())
        out.append(
            (
                "Tracked lines, total",
                str(total),
                change(
                    lambda p: _change(
                        total,
                        None if is_missing(p["lines"]) else sum(p["lines"].values()),
                    )
                ),
            )
        )
        for lang in langs:
            now = nums["lines"].get(lang, 0)
            out.append(
                (
                    f"Tracked lines, {lang}",
                    str(now),
                    change(
                        lambda p, lang=lang, now=now: _change(
                            now,
                            None if is_missing(p["lines"]) else p["lines"].get(lang, 0),
                        )
                    ),
                )
            )
    tests = nums["tests"]
    out.append(
        (
            "Tests",
            _tests_text(tests),
            change(lambda p: _tests_change(tests, p["tests"])),
        )
    )
    seam, load = nums["seam_seconds"], nums.get("seam_load")
    seam_text = _value_text(seam, " s")
    if load is not None and not is_missing(seam):
        seam_text += f" (1-minute load {load:.1f})"
    out.append(
        (
            "Full-seam seconds",
            seam_text,
            change(lambda p: _change(seam, p["seam_seconds"], " s")),
        )
    )
    clone = nums["clone_percent"]
    out.append(
        (
            "Clone percentage",
            _value_text(clone, "%"),
            change(lambda p: _change(clone, p["clone_percent"], "%")),
        )
    )
    worst = nums["worst_crap"]
    if is_missing(worst):
        out.append(
            (
                "Ten worst CRAP scores",
                f"missing: {worst['missing']}",
                change(lambda p: "not comparable: missing now"),
            )
        )
    else:
        text = (
            "; ".join(
                f"{r['name']} {r['crap']:.1f} ({r['file']}:{r['line']})" for r in worst
            )
            or "none at or above the audit's floor"
        )
        top = worst[0]["crap"] if worst else None

        def crap_change(p):
            if is_missing(p["worst_crap"]):
                return "not comparable: missing in the last sweep"
            before = p["worst_crap"][0]["crap"] if p["worst_crap"] else None
            if top is None or before is None:
                return (
                    "no change" if top == before else f"worst score: {before} -> {top}"
                )
            return "worst score " + _change(top, before)

        out.append(("Ten worst CRAP scores", text, change(crap_change)))
    return out
