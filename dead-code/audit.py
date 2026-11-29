#!/usr/bin/env python3
"""Pass one of dead-code: parse vulture's text output into findings rows.

vulture has no JSON output — its text format is the stable contract:
`path/to/file.py:LINE: unused <kind> '<name>' (<NN>% confidence)`.
`parse_vulture` extracts file/line/category/confidence mechanically; it never
decides dead vs dynamically-reached — that's the judgment pass (SKILL.md)
reading these rows and re-bucketing them.

ponytail: only the `unused <kind> '<name>' (<NN>% confidence)` line shape is
parsed — vulture's other line shape (`unreachable code after 'return' (100%
confidence)`, no quoted name) isn't in the stable-format contract and is out
of scope here.
"""

import json
import os
import re
import subprocess
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness")
)
import auditlib

_VULTURE_LINE_RE = re.compile(
    r"^(?P<file>.+):(?P<line>\d+): unused (?P<kind>[\w ]+) '(?P<name>[^']+)' \((?P<confidence>\d+)% confidence\)$"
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
        m = _VULTURE_LINE_RE.match(line.strip())
        if not m:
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
    scope = os.path.realpath(scope)
    top = subprocess.run(
        ["git", "-C", scope, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    stop = (
        os.path.realpath(top.stdout.strip())
        if top.returncode == 0
        else os.path.abspath(os.sep)
    )
    d = scope
    while True:
        if os.path.isfile(os.path.join(d, "package.json")):
            return d
        if d == stop or os.path.dirname(d) == d:
            raise KnipFailed(
                f"knip needs a package.json at or above {scope} (up to {stop}) and there is none; "
                "this audit's JavaScript pass cannot run on this repo"
            )
        d = os.path.dirname(d)


def run_knip(root, knip_bin=None):
    """Run the pinned knip over `root` and return its parsed rows.

    knip runs from the nearest `package.json` at or above `root` (it refuses a
    directory with none); rows outside `root` are dropped and the rest are
    made `root`-relative. knip exits 1 when it has findings, so 0 and 1 both
    carry a report; any other exit, a tool that cannot start, or no
    `package.json` raises `KnipFailed`. Nothing is downloaded: the tool is
    the one package-lock.json pins.
    """
    knip_bin = knip_bin or auditlib.node_tool("knip", "KNIP_BIN")
    scope = os.path.realpath(root)
    project = _package_root(scope)
    done = auditlib.run_node_tool(knip_bin, ["--reporter", "json"], project, KnipFailed)
    if done.returncode not in (0, 1):
        raise KnipFailed(f"knip exited {done.returncode}: {done.stderr.strip()[:500]}")
    rows = []
    for row in parse_knip(done.stdout):
        rel = os.path.relpath(os.path.join(project, row["file"]), scope).replace(
            os.sep, "/"
        )
        if not rel.startswith("../"):
            rows.append({**row, "file": rel})
    return rows


def main(argv):
    if argv[1:2] == ["--knip"] and len(argv) == 3:
        try:
            rows = run_knip(argv[2])
        except KnipFailed as exc:
            print(f"dead-code: {exc}", file=sys.stderr)
            sys.exit(2)
        for row in rows:
            print(json.dumps(row))
        return
    auditlib.run_cli(argv, parse_vulture)


if __name__ == "__main__":
    main(sys.argv)
