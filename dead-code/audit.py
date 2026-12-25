#!/usr/bin/env python3
"""Pass one of dead-code: vulture's text output into findings rows.

vulture has no JSON output; its text format is the contract:
`path/to/file.py:LINE: unused <kind> '<name>' (<NN>% confidence)`. Every row
is `unsure`: dead versus dynamically reached is the judgment pass's call.

A file vulture could not read (stderr `x.py:1: invalid syntax at "def g(:"`)
is a row too, category `unreadable-file`: nothing in it was checked. A broken
file never stops the audit, and vulture's exit code is no guide to one."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib

_VULTURE_LINE_RE = re.compile(
    r"^(?P<file>.+):(?P<line>\d+): unused (?P<kind>[\w ]+) '(?P<name>[^']+)' \((?P<confidence>\d+)% confidence\)$"
)
_REACHABILITY_LINE_RE = re.compile(
    r"^(?P<file>.+):(?P<line>\d+): (?P<message>(?:unreachable|unsatisfiable|redundant) .+) \((?P<confidence>\d+)% confidence\)$"
)
# `<file>:<line>: <syntax error>` or `<file>: invalid source code "<why>"`;
# a Python warning line (`SyntaxWarning: ...`) is not a read failure.
_UNREADABLE_RE = re.compile(
    r"^(?P<file>.+?)(?::(?P<line>\d+))?: "
    r"(?P<message>(?!unused |unreachable |unsatisfiable |redundant |\w*Warning: ).+)$"
)


def parse_vulture(text):
    """Raw vulture stdout -> findings rows. Pure; every row is `unsure` with
    an empty `failure`."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Traceback (most recent call last)"):
            raise ValueError("vulture crashed: " + text[:300])
        r = _REACHABILITY_LINE_RE.match(line)
        if r:
            rows.append(
                auditlib.finding(
                    "unsure",
                    r.group("file"),
                    int(r.group("line")),
                    "unreachable-code",
                    r.group("message"),
                    confidence=int(r.group("confidence")),
                )
            )
            continue
        m = _VULTURE_LINE_RE.match(line)
        if not m:
            u = _UNREADABLE_RE.match(line)
            if u and u.group("file").endswith((".py", ".pyi", ".pyw")):
                rows.append(
                    auditlib.finding(
                        "unsure",
                        u.group("file"),
                        int(u.group("line") or 1),
                        "unreadable-file",
                        f"this file was not checked, vulture could not read it: {u.group('message')}",
                    )
                )
            continue
        kind = m.group("kind").strip()
        name = m.group("name")
        confidence = int(m.group("confidence"))
        rows.append(
            auditlib.finding(
                "unsure",
                m.group("file"),
                int(m.group("line")),
                f"unused-{kind.replace(' ', '-')}",
                f"unused {kind} '{name}'",
                confidence=confidence,
            )
        )
    return rows


class KnipFailed(RuntimeError):
    """knip did not produce its report. Never an empty findings list: a tool
    that did not run says nothing about the code."""


# knip's JSON report groups each file's issues under these keys. Dependency
# keys (dependencies, unlisted, binaries, ...) are the `dependencies` audit's.
_KNIP_KINDS = (("exports", "export"), ("types", "type"))


class NoPackageJson(KnipFailed):
    """The one failure that is a stated gap, not a failed audit: there is no
    project for knip to read."""


NO_PACKAGE_JSON_GAP = "JS pass not run: no package.json"


def parse_knip(text):
    """knip's `--reporter json` output -> findings rows, all `unsure`: an
    unused file is one row at line 1, an unused export or type one row at its
    line. Text that is not knip's report raises `KnipFailed`."""
    try:
        issues = json.loads(text)["issues"]
        if not isinstance(issues, list):
            raise TypeError("issues is not a list")
    except (ValueError, KeyError, TypeError) as exc:
        raise KnipFailed(
            f"knip output is not its JSON report ({exc}): {text[:200]!r}"
        ) from None
    rows = []
    for issue in issues:
        rows.extend(
            auditlib.finding(
                "unsure",
                issue["file"],
                1,
                "unused-file",
                f"unused file '{item['name']}'",
            )
            for item in issue.get("files", [])
        )
        rows.extend(
            auditlib.finding(
                "unsure",
                issue["file"],
                item["line"],
                f"unused-{kind}",
                f"unused {kind} '{item['name']}'",
            )
            for key, kind in _KNIP_KINDS
            for item in issue.get(key, [])
        )
    return rows


def _package_root(scope):
    scope = Path(scope).resolve()
    top = subprocess.run(
        ["git", "-C", str(scope), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    stop = (
        Path(top.stdout.strip()).resolve()
        if top.returncode == 0
        else Path(scope.anchor)
    )
    d = scope
    while True:
        if (d / "package.json").is_file():
            return d
        if d == stop or d.parent == d:
            raise NoPackageJson(NO_PACKAGE_JSON_GAP)
        d = d.parent


def run_knip(root, knip_bin=None):
    """The pinned knip's parsed rows for `root`, made `root`-relative; rows
    outside `root` are dropped. knip runs from the nearest `package.json` at
    or above `root`. It exits 1 when it has findings, so 0 and 1 both carry a
    report; any other exit, a tool that cannot start or a missing `root`
    raises `KnipFailed`, and no `package.json` its subclass `NoPackageJson`.
    Nothing is downloaded."""
    knip_bin = knip_bin or auditlib.node_tool("knip", "KNIP_BIN")
    scope = Path(root).resolve()
    if not scope.exists():
        raise KnipFailed(f"no such scope: {root}")
    project = _package_root(scope)
    done = auditlib.run_tool(knip_bin, ["--reporter", "json"], project, KnipFailed)
    if done.returncode not in (0, 1):
        raise KnipFailed(f"knip exited {done.returncode}: {done.stderr.strip()[:500]}")
    rows = []
    for row in parse_knip(done.stdout):
        rel = os.path.relpath(project / row["file"], scope).replace(os.sep, "/")
        if not rel.startswith("../"):
            rows.append({**row, "file": rel})
    return rows


def main(argv):
    if argv[1:2] == ["--knip"]:
        if len(argv) != 5 or argv[3] != "--report-dir":
            print(
                "usage: audit.py --knip <scope> --report-dir <report-dir>",
                file=sys.stderr,
            )
            sys.exit(2)
        if not Path(argv[4]).is_dir():
            print(f"dead-code: no such report folder: {argv[4]}", file=sys.stderr)
            sys.exit(2)
        try:
            rows = run_knip(argv[2])
        except NoPackageJson as exc:
            Path(argv[4], auditlib.GAP_FILE).write_text(str(exc), encoding="utf-8")
            print(f"dead-code: {exc}", file=sys.stderr)
            sys.exit(3)
        except KnipFailed as exc:
            print(f"dead-code: {exc}", file=sys.stderr)
            sys.exit(2)
        for row in rows:
            print(json.dumps(row))
        return
    auditlib.run_cli(argv, parse_vulture)


if __name__ == "__main__":
    main(sys.argv)
