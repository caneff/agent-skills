#!/usr/bin/env python3
"""Pass one of docstring-coverage: parse ruff D1xx JSON into findings rows.

One row per ruff D1xx hit. Private and already-documented symbols are
absent from ruff's output by its own rule semantics, so nothing is filtered
here; document versus skip is the judgment pass's call (SKILL.md)."""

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
    """Raw ruff D1xx JSON text -> findings rows. Pure. `bucket` is
    "document": a D1xx hit is a missing-docstring candidate by construction;
    `failure` is left empty for the judgment pass."""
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
