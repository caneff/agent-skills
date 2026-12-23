#!/usr/bin/env python3
"""Pass one of docstring-coverage: parse ruff D1xx JSON into findings rows.

`parse_findings` pulls one finding row per ruff D1xx hit (private and
already-documented symbols are naturally absent from that output — ruff's
own rule semantics do the filtering, no hand-filter here). It never judges document vs skip — that's the judgment pass (SKILL.md)
reading these rows and re-bucketing them.
"""

import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib

_CATEGORY = {
    "D100": "missing-module-docstring",
    "D101": "missing-class-docstring",
    "D102": "missing-method-docstring",
    "D103": "missing-function-docstring",
    "D104": "missing-package-docstring",
    "D105": "missing-magic-method-docstring",
    "D106": "missing-class-docstring",
    "D107": "missing-init-docstring",
}


def parse_findings(ruff_json):
    """Parse ruff's D1xx JSON into findings rows.

    Pure: raw captured ruff JSON text in, a list
    of findings-schema dict rows out. No subprocess, no filesystem. `bucket`
    defaults to "document" — a ruff D1xx hit is a real missing-docstring
    candidate by construction, same reasoning error-handling's parser uses
    for a caught-and-dropped exception. `failure` is empty — the
    document-vs-skip verdict is the judgment pass's job.
    """
    rows = []
    for item in json.loads(ruff_json):
        category = _CATEGORY.get(item["code"])
        if category is None:
            continue
        rows.append(
            auditlib.finding(
                "document",
                item["filename"],
                item["location"]["row"],
                category,
                f"{category.replace('-', ' ')} at {item['filename']}:{item['location']['row']}",
            )
        )
    return rows


def main(argv):
    auditlib.run_cli(
        argv,
        parse_findings,
        usage="usage: audit.py <ruff.json>",
    )


if __name__ == "__main__":
    main(sys.argv)
