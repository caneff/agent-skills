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

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness"))
import auditlib  # noqa: E402

_VULTURE_LINE_RE = re.compile(r"^(?P<file>.+):(?P<line>\d+): unused (?P<kind>[\w ]+) '(?P<name>[^']+)' \((?P<confidence>\d+)% confidence\)$")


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
        raise KnipFailed(f"knip output is not its JSON report ({exc}): {text[:200]!r}") from None
    rows = []
    for issue in issues:
        for item in issue.get("files", []):
            rows.append(auditlib.finding("unsure", issue["file"], 1, "unused-file", f"unused file '{item['name']}'"))
        for key, kind in _KNIP_KINDS:
            for item in issue.get(key, []):
                rows.append(auditlib.finding("unsure", issue["file"], item["line"], f"unused-{kind}", f"unused {kind} '{item['name']}'"))
    return rows


def default_knip_bin():
    """`KNIP_BIN` when set, else the knip the repo's lockfile installs."""
    return os.environ.get("KNIP_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "node_modules", ".bin", "knip")


def run_knip(root, knip_bin=None):
    """Run the installed knip over `root` and return its parsed rows.

    knip exits 1 when it has findings, so 0 and 1 both carry a report; any
    other exit, or a tool that is not installed, raises `KnipFailed`. Nothing
    is downloaded: the tool is the one package-lock.json pins.
    """
    knip_bin = knip_bin or default_knip_bin()
    try:
        done = subprocess.run([knip_bin, "--reporter", "json"], cwd=root, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise KnipFailed(f"knip is not installed ({exc}); run `npm ci` in the skills repo root") from None
    if done.returncode not in (0, 1):
        raise KnipFailed(f"knip exited {done.returncode}: {done.stderr.strip()[:500]}")
    return parse_knip(done.stdout)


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
