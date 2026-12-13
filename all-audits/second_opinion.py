"""The second opinion's comparison (#2481): which findings both models raised
and which only one did, read from two `findings.jsonl` logs.

Two rows are the same finding when `file` and `category` match and their
`line` values are within `LINE_TOLERANCE`; `bucket` need not match. Matching
is one to one, nearest line first. Rows in the audit's kept buckets are left
out first. A row that is not a JSON object, or lacks a string `file`, a
string `category` or an integer `line`, is skipped and counted."""

import dataclasses
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / "harness"))

import agy_half
import findings_log
import ignore_match
from audits_data import KEPT_BUCKETS

LINE_TOLERANCE = 3
NOT_COMPARED = "not compared: no findings log"


@dataclasses.dataclass
class Comparison:
    both: list
    claude_only: list
    agy_only: list
    unreadable: int = 0
    error: str = ""  # a log that exists but could not be read (not a missing one)


def _readable(row):
    return (
        isinstance(row.get("file"), str)
        and isinstance(row.get("category"), str)
        and isinstance(row.get("line"), int)
        and not isinstance(row.get("line"), bool)
    )


def _load(path, kept):
    """(rows to compare, unreadable count) of the log at `path`; a log that
    cannot be read raises `OSError`, a missing one `FileNotFoundError`."""
    log = findings_log.read(path)
    rows = [r for r in log.rows if str(r.get("bucket", "")).lower() not in kept]
    good = [r for r in rows if _readable(r)]
    return good, len(log.corrupt) + len(rows) - len(good)


def compare(claude_log, agy_log, kept_buckets):
    """The `Comparison` of two findings logs; None when either log is missing,
    and a `Comparison` whose `error` names the read error when one exists but
    cannot be read."""
    try:
        claude, bad_c = _load(claude_log, kept_buckets)
        agy, bad_a = _load(agy_log, kept_buckets)
    except FileNotFoundError:
        return None
    except OSError as e:
        return Comparison([], [], [], error=f"{type(e).__name__}: {e}")
    pairs = sorted(
        (abs(c["line"] - a["line"]), i, j)
        for i, c in enumerate(claude)
        for j, a in enumerate(agy)
        if (c["file"], c["category"]) == (a["file"], a["category"])
        and abs(c["line"] - a["line"]) <= LINE_TOLERANCE
    )
    used_c, used_a, both = set(), set(), []
    for _, i, j in pairs:
        if i not in used_c and j not in used_a:
            used_c.add(i)
            used_a.add(j)
            both.append(claude[i])
    return Comparison(
        both,
        [r for i, r in enumerate(claude) if i not in used_c],
        [r for j, r in enumerate(agy) if j not in used_a],
        bad_c + bad_a,
    )


def compare_collection(collection, outcomes, matches):
    """`{audit: Comparison or None}` for each audit whose `outcomes` status is
    `done` or `reused`. The ignore file's `matches` are applied to the agy side
    first, so a dropped finding is in no list; the Claude side was filtered by
    the caller."""
    agy_root = Path(collection, agy_half.AGY_DIR)
    result = {}
    for name, outcome in outcomes.items():
        if outcome["status"] not in (agy_half.DONE, agy_half.REUSED):
            continue
        ignore_match.apply(str(agy_root), name, matches)
        result[name] = compare(
            Path(collection, name, findings_log.LOG_FILE),
            agy_root / name / findings_log.LOG_FILE,
            KEPT_BUCKETS.get(name, ()),
        )
    return result


def _list(title, rows):
    items = "".join(
        f"<li>{html.escape(r['file'])}:{r['line']} {html.escape(r['category'])}</li>"
        for r in rows
    )
    return f"<p>{title} ({len(rows)})</p><ul>{items}</ul>"


def render(comparison):
    """The comparison note under a second-opinion cell."""
    if comparison is None:
        return f"<p>{NOT_COMPARED}</p>"
    if comparison.error:
        why = html.escape(comparison.error)
        return f"<p>not compared: could not read a findings log ({why})</p>"
    out = (
        _list("Both", comparison.both)
        + _list("Claude only", comparison.claude_only)
        + _list("agy only", comparison.agy_only)
    )
    if comparison.unreadable:
        out += f"<p>{comparison.unreadable} unreadable rows</p>"
    return out
