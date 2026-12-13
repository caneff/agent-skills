"""The second opinion in the audit record (#2482): each audit's agy status and
its agy-only finding count, read from the collection the sweep left. Claude's
verdict and failed list never read this."""

import html
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / "harness"))

import second_opinion


def status_line(outcome):
    """One audit's agy status for the record: `done`, or the status and why.
    A reason that already opens with the status (`skipped: agy quota reached`)
    is not prefixed again."""
    status, reason = outcome["status"], outcome.get("reason")
    if not reason:
        return status
    return reason if reason.startswith(f"{status}: ") else f"{status}: {reason}"


def fields(collection, outcomes):
    """`RecordModel` keywords: `agy` (`{audit: status line}`) and `agy_only`
    (`{audit: agy-only count}`) for a sweep's agy `outcomes`. An audit with no
    comparison (failed run, no findings log, an unreadable one) has no count,
    and the record says `not compared`, never 0."""
    compared = second_opinion.compare_collection(collection, outcomes, ())
    return {
        "agy": {n: status_line(o) for n, o in outcomes.items()},
        "agy_only": {
            n: len(c.agy_only) for n, c in compared.items() if c and not c.error
        },
    }


def link(collection, report, page_dir):
    """The multi-repo page's link to one agy report, relative to `page_dir`."""
    href = html.escape(os.path.relpath(str(Path(collection, report)), page_dir))
    return f' (<a href="{href}">agy</a>)'
