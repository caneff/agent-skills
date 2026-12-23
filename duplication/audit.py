#!/usr/bin/env python3
"""Pass one of duplication: parse jscpd's JSON output into findings rows.

jscpd is JSON-native — `jscpd --reporters json --output <dir> <scope>` writes
`<dir>/jscpd-report.json` with a `.duplicates[]` array. `parse_jscpd`
extracts one findings row per duplicate pair; it never judges consolidate vs
keep — that's the judgment pass (SKILL.md) reading these rows and
re-bucketing them. `parse_jscpd_json` does the same for the separate
JSON-only run (`audit.py --json <report>`): one row per pair of different
files.
"""

import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib


def parse_jscpd(json_str):
    """Parse jscpd's JSON report into findings rows.

    Pure: raw jscpd JSON text in, a list of findings-schema dict rows out. No
    subprocess, no filesystem. `bucket` defaults to "consolidate" — a token
    clone is a real clone by construction — the judgment pass can downgrade
    it to "keep" for intentional/acceptable duplication. `failure` is empty;
    naming the concrete drift is the judgment pass's job.
    """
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
    """Parse the JSON-only jscpd run into one row per pair of different files.

    Pure, like `parse_jscpd`. The run reports every match, so a pair of files
    sharing several blocks is several duplicates and a file repeating itself is
    some more: the repeats inside one file are dropped, and each pair keeps
    its largest block, the row's `extra.clone_lines`.
    """
    largest = {}  # frozenset of the two file names -> the biggest duplicate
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
