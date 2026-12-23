#!/usr/bin/env python3
"""Pass one of dead-code: parse vulture's text output into findings rows.

vulture has no JSON output — its text format is the stable contract:
`path/to/file.py:LINE: unused <kind> '<name>' (<NN>% confidence)`.
`parse_vulture` extracts file/line/category/confidence mechanically; it never
decides dead vs dynamically-reached — that's the judgment pass (SKILL.md)
reading these rows and re-bucketing them.

Three more line shapes become rows, all `unsure`: vulture's reachability
lines (`unreachable code after 'return'`, `unsatisfiable 'if' condition`,
`redundant if-condition`, `unreachable 'else' block`, category
`unreachable-code`), and the line vulture prints, on stderr, for a file it
could not read (`x.py:1: invalid syntax at "def g(:"`, category
`unreadable-file`): nothing in that file was checked. A broken file never
stops the audit, and vulture's exit code is no guide to one.
"""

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
    """Parse vulture's text output into findings rows.

    Pure: raw vulture stdout in, a list of findings-schema dict rows out. No
    subprocess, no filesystem. `bucket` defaults to "unsure" and `failure` is
    empty — the dead/dynamic/unsure verdict is the LLM-triage pass's job, not
    this parser's.
    """
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Traceback (most recent call last)"):
            # a crashed vulture is no clean scope, so say so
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
    that did not run says nothing about the code (defect class 1)."""


# knip's JSON report groups each file's issues under these keys. Dependency
# keys (dependencies, unlisted, binaries, ...) are the `dependencies` audit's.
_KNIP_KINDS = (("exports", "export"), ("types", "type"))


class NoPackageJson(KnipFailed):
    """The one failure that is a stated gap, not a failed audit: there is no
    project for knip to read (#2987)."""


NO_PACKAGE_JSON_GAP = "JS pass not run: no package.json"


def parse_knip(text):
    """Parse knip's `--reporter json` output into findings rows.

    Pure, like `parse_vulture`: `bucket` is "unsure", the judgment pass
    decides. An unused file is one row at line 1; an unused export or type is
    one row at its line. Text that is not knip's report raises `KnipFailed`.
    """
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
    """The nearest directory at or above `scope` holding a `package.json`,
    stopping at the git work tree's top (or the filesystem root outside git).
    knip reads its project from there and refuses a directory with none."""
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
    """Run the pinned knip over `root` and return its parsed rows.

    knip runs from the nearest `package.json` at or above `root` (it refuses a
    directory with none); rows outside `root` are dropped and the rest are
    made `root`-relative. knip exits 1 when it has findings, so 0 and 1 both
    carry a report; any other exit, a tool that cannot start, or a `root` that
    does not exist raises `KnipFailed`, and no `package.json` raises its
    subclass `NoPackageJson`. Nothing is downloaded: the tool is
    the one package-lock.json pins.
    """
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
