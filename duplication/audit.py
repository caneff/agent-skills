#!/usr/bin/env python3
"""Pass one of duplication: parse jscpd's JSON output into findings rows.

`jscpd --reporters json --output <dir> <scope>` writes `<dir>/jscpd-report.json` with a
`.duplicates[]` array. `parse_jscpd` makes one row per duplicate pair and never judges
consolidate vs keep: that is the judgment pass (SKILL.md). `parse_jscpd_json` does the same
for the JSON-only run (`audit.py --json <report>`): one row per pair of different files.
"""

import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib


def parse_jscpd(json_str):
    """jscpd's JSON report as findings rows. `bucket` defaults to "consolidate": a token clone is
    a real clone, and the judgment pass may downgrade it to "keep". `failure` is left empty
    for that pass to fill."""
    data = json.loads(json_str)
    rows = []
    for dup in data.get("duplicates", []):
        first = dup["firstFile"]
        second = dup["secondFile"]
        tokens = dup["tokens"]
        row = auditlib.finding(
            "consolidate",
            first["name"],
            first["start"],
            "token-clone",
            f"{first['name']}:{first['start']} duplicates {second['name']}:{second['start']} ({tokens} tokens)",
            clone_tokens=tokens,
        )
        row["owner"] = f"{second['name']}:{second['start']}"
        rows.append(row)
    return rows


def parse_jscpd_json(json_str):
    """The JSON-only jscpd run as one row per pair of different files. The run reports every
    match: repeats inside one file are dropped, and each pair keeps its largest block, the
    row's `extra.clone_lines`."""
    largest = {}
    for dup in json.loads(json_str).get("duplicates", []):
        first, second = dup["firstFile"]["name"], dup["secondFile"]["name"]
        if first == second:
            continue
        pair = frozenset((first, second))
        if pair not in largest or dup["lines"] > largest[pair]["lines"]:
            largest[pair] = dup
    rows = []
    for dup in largest.values():
        first, second = dup["firstFile"], dup["secondFile"]
        row = auditlib.finding(
            "consolidate",
            first["name"],
            first["start"],
            "data-clone",
            f"{first['name']}:{first['start']} shares {dup['lines']} lines of JSON with "
            f"{second['name']}:{second['start']}",
            clone_lines=dup["lines"],
            clone_tokens=dup["tokens"],
        )
        row["owner"] = f"{second['name']}:{second['start']}"
        rows.append(row)
    return sorted(rows, key=lambda r: (r["file"], r["line"]))


def main(argv):
    if argv[1:2] == ["--json"]:
        # run_cli reads the report path from argv[1]: drop the flag so it is.
        auditlib.run_cli(argv[1:], parse_jscpd_json)
        return
    auditlib.run_cli(argv, parse_jscpd)


if __name__ == "__main__":
    main(sys.argv)
