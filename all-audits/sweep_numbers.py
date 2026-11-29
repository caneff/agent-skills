"""The per-sweep numbers (#2081): a few size and speed figures each sweep
records, and how each changed since the last stored sweep of the repo.

Report only: nothing is gated on them. A number whose source did not run is
`{"missing": why}`, never 0, and a change is never computed from a missing
side (`AGENTS.md` § Recurring defect classes, class 1).

`gather` reads one swept checkout and its collection; `document` adds the
last stored sweep's numbers; `rows` is the one rendering both the sweep index
and the audit record print. The document is stored as `sweep-numbers.json`
in the collection, so it travels into the stored sweep.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "harness"))
import findings_log
import stored_sweeps
from procs import scrubbed_env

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
_PY_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")
_JS_TEST_FILE = re.compile(r"\.(test|spec)\.(js|cjs|mjs|ts|tsx)$")
_PY_TEST = re.compile(r"^\s*(async\s+)?def test_", re.M)
_JS_TEST = re.compile(r"^\s*(it|test)(\.\w+)?\s*\(", re.M)
_SEAM_LINE = re.compile(r"\*\*Seam\*\*:\s*`([^`]+)`")


def missing(why):
    return {"missing": why}


def is_missing(value):
    return isinstance(value, dict) and "missing" in value


def _tracked(checkout):
    """(paths, None) of the checkout's tracked files, or (None, why)."""
    try:
        out = subprocess.run(
            ["git", "-C", checkout, "ls-files", "-z"],
            capture_output=True,
            check=True,
            timeout=60,
            env=scrubbed_env(),
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"git ls-files failed ({e})"
    return [p for p in out.decode("utf-8", "replace").split("\0") if p], None


def _text(checkout, path):
    """The file's text, or None for a file that is binary, unreadable or not a regular file."""
    full = os.path.join(checkout, path)
    if not os.path.isfile(full) or os.path.islink(full):
        return None
    try:
        data = Path(full).read_bytes()
    except OSError:
        return None
    return None if b"\0" in data else data.decode("utf-8", "replace")


def lines_by_language(checkout, tracked):
    """{language: lines} over the tracked files, `Other` for an extension not listed."""
    counts = {}
    for path in tracked:
        text = _text(checkout, path)
        if text is None:
            continue
        lang = LANGUAGES.get(os.path.splitext(path)[1].lower(), "Other")
        counts[lang] = counts.get(lang, 0) + len(text.splitlines())
    return counts


def count_tests(checkout, tracked):
    """Python `def test_` functions in test files plus JS/TS `it(`/`test(` calls in
    `*.test.*`/`*.spec.*` files. A repo with no test file this recognises is
    missing, not 0: the runner may be one this does not read."""
    files = [p for p in tracked if _PY_TEST_FILE.search(p) or _JS_TEST_FILE.search(p)]
    if not files:
        return missing(
            "no test file of a recognised kind (Python test_*/*_test.py, JS *.test.*/*.spec.*)"
        )
    total = 0
    for path in files:
        text = _text(checkout, path)
        if text is None:
            continue
        total += len((_PY_TEST if path.endswith(".py") else _JS_TEST).findall(text))
    return total


def declared_seam(checkout):
    """The command AGENTS.md's `**Seam**:` line names, or None."""
    path = os.path.join(checkout, "AGENTS.md")
    if not os.path.isfile(path):
        return None
    match = _SEAM_LINE.search(Path(path).read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def _run_shell(cmd, cwd, timeout):
    return subprocess.run(
        cmd,
        shell=True,
        cwd=cwd,
        capture_output=True,
        timeout=timeout,
        env=scrubbed_env(),
    ).returncode


def seam_seconds(checkout, run=_run_shell, clock=time.monotonic):
    """Seconds the repo's declared full seam takes, or missing: no seam declared, switched
    off, timed out, or a red run (a failing run's time is not the seam's)."""
    cmd = declared_seam(checkout)
    if cmd is None:
        return missing("the repo declares no seam")
    if os.environ.get(NO_SEAM_ENV) == "1":
        return missing(f"{NO_SEAM_ENV}=1")
    start = clock()
    try:
        code = run(cmd, checkout, SEAM_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return missing(f"the seam `{cmd}` passed {SEAM_TIMEOUT_S} s")
    except OSError as e:
        return missing(f"the seam `{cmd}` did not start ({e})")
    elapsed = clock() - start
    return (
        round(elapsed, 1) if code == 0 else missing(f"the seam `{cmd}` exited {code}")
    )


def clone_percent(manifests_dir, ran):
    """The percentage `duplication` put in its manifest's `numbers.clone_percent`."""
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
    `[{"name", "file", "line", "crap"}]` (an empty list: nothing scored at or above
    the audit's floor). A row without a numeric `extra.crap` makes the whole number missing."""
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
            return missing(
                f"a crap-audit finding row carries no numeric extra.crap ({row.get('file', '?')}:{row.get('line', '?')})"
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


def gather(
    checkout, collection, manifests_dir, ran, run_seam=_run_shell, clock=time.monotonic
):
    """The numbers of one sweep. `ran` is the audits that ran this sweep and did not fail."""
    tracked, why = _tracked(checkout)
    if why:
        lines = tests = missing(why)
    else:
        lines, tests = (
            lines_by_language(checkout, tracked),
            count_tests(checkout, tracked),
        )
    return {
        "lines": lines,
        "tests": tests,
        "seam_seconds": seam_seconds(checkout, run_seam, clock),
        "clone_percent": clone_percent(manifests_dir, ran),
        "worst_crap": worst_crap(collection, ran),
    }


def read_numbers(sweep_collection):
    """(document, None) from a stored collection's numbers file, or (None, why)."""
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
    """What the last stored sweep of repo `name` before `sweep_id` left: None when there is
    none (no change column), else `{"sweep", "numbers"}` or `{"sweep", "why"}` when that
    sweep recorded none to read."""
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
    """The stored document: `numbers` and the earlier sweep's (None for a sweep whose repo
    name and id are unknown, as a standalone sweep's)."""
    return {
        "numbers": numbers,
        "previous": previous_of(name, sweep_id) if name and sweep_id else None,
    }


def write(collection, doc):
    stored_sweeps.write_json(os.path.join(collection, FILE), doc)


def _num(value, unit):
    return f"{value:g}{unit}" if isinstance(value, float) else f"{value}{unit}"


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


def rows(doc):
    """[(label, value text, change text or None)]: one row per number (one per language for
    lines). The change is None for every row when there is no earlier stored sweep."""
    nums, prev = doc["numbers"], doc.get("previous")
    if prev is None:

        def change(_fn):
            return None
    elif "numbers" not in prev:

        def change(_fn):
            return f"not comparable: {prev['why']}"
    else:

        def change(fn):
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
    for label, key, unit in (
        ("Tests", "tests", ""),
        ("Full-seam seconds", "seam_seconds", " s"),
        ("Clone percentage", "clone_percent", "%"),
    ):
        now = nums[key]
        text = f"missing: {now['missing']}" if is_missing(now) else _num(now, unit)
        out.append(
            (
                label,
                text,
                change(
                    lambda p, now=now, key=key, unit=unit: _change(now, p[key], unit)
                ),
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
