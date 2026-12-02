#!/usr/bin/env python3
"""Pass one of error-handling for Python: run ruff and bandit over a scope and
merge their JSON output into findings rows.

`audit.py --run <scope>` runs the pinned ruff (`--select
BLE,TRY,B904,SIM105`) and the pinned bandit (`-t B110,B112`) from the skills
repo's `.venv` (`$RUFF_BIN` / `$BANDIT_BIN` name another for the tests), never
one on PATH and never fetched (#2214). A tool that is not installed, fails or
prints something other than its JSON is `INCONCLUSIVE: <why>` on stderr, exit
3, no rows: a failed audit is never an empty findings list.

`parse_findings` merges both outputs into rows (`audit.py <ruff.json>
<bandit.json>` runs it over captured files); it never judges justified vs
unjustified, which is the judgment pass (SKILL.md) reading these rows and
re-bucketing them. Both tools get the SAME absolute scope path, so their
`filename` fields match and same-line hits from the two merge into one row.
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
    "SIM105": "try-except-pass",
    "B110": "try-except-pass",
    "B112": "try-except-continue",
    "B904": "raise-without-from",
}
# lower index wins when >1 category fires on the same line. "try-consider"
# has no direct _CATEGORY entry — it's the fallback for any ruff TRY0xx code,
# assigned in _category() below.
_PRIORITY = [
    "bare-except",
    "raise-without-from",
    "try-except-continue",
    "try-except-pass",
    "try-consider",
]


def _category(code):
    if code in _CATEGORY:
        return _CATEGORY[code]
    if code.startswith("TRY"):
        return "try-consider"
    return None


def parse_findings(ruff_json, bandit_json):
    """Parse ruff's and bandit's JSON output into findings rows.

    Pure: raw captured JSON text for both tools in, a list of findings-schema
    dict rows out. No subprocess, no filesystem. `bucket` defaults to "fix" —
    a caught-and-dropped exception is a real smell by construction, same
    reasoning `duplication`'s parser uses for a token clone — pass two
    downgrades a row to "justified" once it reads the except in context. Hits
    from the two tools on the same (file, line) merge into one row noting
    every code that fired. A file either tool could not parse (ruff's
    `invalid-syntax`, bandit's `errors`) was not judged: one `unparsed` row.
    """
    hits = {}  # (file, line) -> list of (code, category, message)
    unparsed = {}  # file -> (line, message), the first report of it
    for item in json.loads(ruff_json):
        # A syntax error comes back whatever was selected, with this code or
        # none: the file was not judged.
        if item["code"] in (None, "invalid-syntax"):
            unparsed.setdefault(
                item["filename"], (item["location"]["row"], item["message"])
            )
            continue
        cat = _category(item["code"])
        if cat is None:
            continue
        key = (item["filename"], item["location"]["row"])
        hits.setdefault(key, []).append((item["code"], cat, item["message"]))
    bandit = json.loads(bandit_json)
    for item in bandit.get("errors", []):
        unparsed.setdefault(item["filename"], (1, item["reason"]))
    for item in bandit.get("results", []):
        cat = _category(item["test_id"])
        if cat is None:
            continue
        key = (item["filename"], item["line_number"])
        hits.setdefault(key, []).append((item["test_id"], cat, item["issue_text"]))

    rows = []
    for (file, line), fired in sorted(
        hits.items(), key=lambda kv: (kv[0][0], kv[0][1])
    ):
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

_SKIPPED = ("node_modules", ".venv", "dist", "vendor", ".git", "build", "worktrees")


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
    """Rows for the Python under `scope`, from the pinned ruff and bandit.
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
            "BLE,TRY,B904,SIM105",
            "--output-format",
            "json",
            str(path),
        ],
    )
    bandit = _run_json(
        "bandit",
        "BANDIT_BIN",
        [
            "-r",
            str(path),
            "-f",
            "json",
            "-t",
            "B110,B112",
            "-q",
            # bandit matches each entry as a substring of the path: the
            # closing slash keeps `build` from dropping `buildtools/`.
            "--exclude",
            ",".join(f"{path}/{d}/" for d in _SKIPPED),
        ],
    )
    return parse_findings(ruff, bandit)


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
        nargs=2,
        usage="usage: audit.py --run <scope> | audit.py <ruff.json> <bandit.json>",
    )


if __name__ == "__main__":
    main(sys.argv)
