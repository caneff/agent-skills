#!/usr/bin/env python3
"""Pass one of error-handling for Python: run ruff over a scope and turn its JSON
output into findings rows, one per handler.

`audit.py --run <scope>` runs the pinned ruff (`--select
BLE001,E722,S110,S112,B904,SIM105`) from the skills repo's `.venv`
(`$RUFF_BIN` names another for the tests), never one on PATH and never fetched
(#2214). A tool that is not installed, fails or prints something other than
its JSON is `INCONCLUSIVE: <why>` on stderr, exit 3, no rows: a failed audit is
never an empty findings list.

`parse_findings` turns the output into rows (`audit.py <ruff.json>` runs it
over a captured file); it never judges justified vs unjustified, which is the
judgment pass (SKILL.md) reading these rows and re-bucketing them. Ruff
reports one handler under several rules (BLE001, S110 at the `except` line,
SIM105 at the `try` line): they merge into one row naming every rule. B904
is a separate finding on the `raise`, so it stays its own row.
"""

import json
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib

_CATEGORY = {
    "BLE001": "bare-except",
    "E722": "bare-except",
    "SIM105": "try-except-pass",
    "S110": "try-except-pass",
    "S112": "try-except-continue",
    "B904": "raise-without-from",
}
# lower index wins when >1 category fires on the same handler.
_PRIORITY = [
    "bare-except",
    "raise-without-from",
    "try-except-continue",
    "try-except-pass",
]


def _merge_onto_handlers(hits, spans):
    """Move hits onto the handler they belong to. A handler is anchored by
    its S110 / S112 hit, whose span covers the `except` clause and its body:
    a hit that starts inside that span (BLE001 on a name on a later line of a
    wrapped `except`) joins it, and so does a SIM105, reported at the `try`
    line, whose span contains the handler. A hit with no anchor stays."""
    anchors = [
        k
        for k, fired in hits.items()
        if any(c in ("S110", "S112") for c, _, _ in fired)
    ]
    for file, row in anchors:
        end = spans[(file, row)]
        for key in sorted(k for k in hits if k[0] == file and k != (file, row)):
            _, other = key
            inside = row < other <= end
            try_line = other < row <= spans[key] and any(
                c == "SIM105" for c, _, _ in hits[key]
            )
            if inside or try_line:
                moved = (
                    hits[key] if inside else [h for h in hits[key] if h[0] == "SIM105"]
                )
                hits[(file, row)].extend(moved)
                hits[key] = [h for h in hits[key] if h not in moved]
                if not hits[key]:
                    del hits[key]


def parse_findings(ruff_json):
    """Parse ruff's JSON output into findings rows.

    Pure: raw captured JSON text in, a list of findings-schema dict rows out.
    No subprocess, no filesystem. `bucket` defaults to "fix" — a
    caught-and-dropped exception is a real smell by construction, same
    reasoning `duplication`'s parser uses for a token clone — pass two
    downgrades a row to "justified" once it reads the except in context. Hits
    on the same handler merge into one row noting every code that fired. A
    file ruff could not parse (`invalid-syntax`) was not judged: one
    `unparsed` row.
    """
    hits = {}  # (file, line) -> list of (code, category, message)
    spans = {}  # (file, line) -> last row of the statement ruff reported
    unparsed = {}  # file -> (line, message), the first report of it
    for item in json.loads(ruff_json):
        # A syntax error comes back whatever was selected, with this code or
        # none: the file was not judged.
        if item["code"] in (None, "invalid-syntax"):
            unparsed.setdefault(
                item["filename"], (item["location"]["row"], item["message"])
            )
            continue
        cat = _CATEGORY.get(item["code"])
        if cat is None:
            continue
        key = (item["filename"], item["location"]["row"])
        hits.setdefault(key, []).append((item["code"], cat, item["message"]))
        spans[key] = max(
            spans.get(key, 0), item.get("end_location", {}).get("row", key[1])
        )
    _merge_onto_handlers(hits, spans)

    rows = []
    for (file, line), fired in sorted(hits.items()):
        codes = sorted({code for code, _, _ in fired})
        category = min({cat for _, cat, _ in fired}, key=_PRIORITY.index)
        rows.append(
            auditlib.finding(
                "fix",
                file,
                line,
                category,
                f"{category.replace('-', ' ')} at {file}:{line} ({', '.join(codes)})",
                codes=codes,
            )
        )
    rows.extend(
        auditlib.finding(
            "unsure",
            file,
            line,
            "unparsed",
            f"unparsed at {file}:{line}: this file was not judged",
            message,
            codes=[],
        )
        for file, (line, message) in sorted(unparsed.items())
    )
    return sorted(rows, key=lambda r: (r["file"], r["line"]))


INCONCLUSIVE_EXIT = 3


class Inconclusive(Exception):
    """The audit could not produce a verdict: distinct from a clean run."""


def _run_json(tool, env_var, args):
    """The stdout of the pinned `tool`, which exits 0 or 1 (findings) with a
    JSON report there; anything else raises `Inconclusive`."""
    done = auditlib.run_tool(
        auditlib.python_tool(tool, env_var), args, None, Inconclusive
    )
    report = auditlib.require_report(tool, done, Inconclusive)
    try:
        json.loads(report)
    except ValueError as exc:
        raise Inconclusive(
            f"{tool}'s output is not its JSON ({exc}): {report[:200]!r}"
        ) from None
    return report


def run(scope):
    """Rows for the Python under `scope`, from the pinned ruff.
    Writes nothing into the swept tree."""
    path = Path(scope).resolve()
    if not path.exists():
        raise Inconclusive(f"no such scope: {path}")
    ruff = _run_json(
        "ruff",
        "RUFF_BIN",
        [
            "check",
            "--no-cache",
            "--select",
            "BLE001,E722,S110,S112,B904,SIM105",
            "--extend-exclude",
            "vendor,build,worktrees,.scratch",
            "--output-format",
            "json",
            str(path),
        ],
    )
    return parse_findings(ruff)


def main(argv):
    if argv[1:2] == ["--run"] and len(argv) == 3:
        try:
            rows = run(argv[2])
        except Inconclusive as exc:
            print(f"INCONCLUSIVE: {exc}", file=sys.stderr)
            sys.exit(INCONCLUSIVE_EXIT)
        for row in rows:
            print(json.dumps(row))
        return
    auditlib.run_cli(
        argv,
        parse_findings,
        usage="usage: audit.py --run <scope> | audit.py <ruff.json>",
    )


if __name__ == "__main__":
    main(sys.argv)
