#!/usr/bin/env python3
"""Pass one of error-handling for shell: shellcheck rows plus a silence scan.

`shell_audit.py <root>` prints one findings row per line of JSON for every
shell file git tracks under `root`. What it reports, the categories and their
priority, and how the judgment pass reads the rows are SKILL.md's (§ Shell).
`ERROR_HANDLING_SHELLCHECK` names another shellcheck binary for the tests.

A shellcheck that cannot run, or whose output is not what `-f json1` prints,
raises `AuditFailed` and the CLI exits non-zero with no rows on stdout: a
failed audit is never an empty findings list (defect class 1)."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
sys.path.insert(0, str(HERE.parent / "tests"))
import auditlib
import pinned_gate

PREFIX = "error-handling"
ERREXIT = re.compile(r"(?:^|\s)set\s+(?:-[a-zA-Z]*e|(?:\S+\s+)*-o\s+errexit)")
SHEBANG_E = re.compile(r"^#!\s*\S*sh\s+-[a-zA-Z]*e")
PIPEFAIL = re.compile(r"\bset\b.*\bpipefail\b")
OR_TRUE = re.compile(r"\|\|\s*(?:true|:)\s*(?:;|&|$|\))")
# stderr sent to /dev/null: `2>/dev/null`, `&>/dev/null`, `>&/dev/null`, or
# stdout sent there and stderr after it (`>/dev/null 2>&1`).
DEVNULL = re.compile(r"(?:2|&)>\s*/dev/null|>&\s*/dev/null|>\s*/dev/null\s+2>&1")
PRIORITY = ["or-true", "devnull-stderr", "no-pipefail", "no-set-e"]


class AuditFailed(RuntimeError):
    """The audit could not run, so it has no findings to report."""


def pinned_shellcheck():
    """The shellcheck to run: the override, else the lockfile's. A pin that
    cannot be found is `AuditFailed`, the same failure as a tool that cannot
    start (`pinned_gate` exits for its seam gates; this module raises)."""
    override = os.environ.get("ERROR_HANDLING_SHELLCHECK")
    if override:
        return override
    try:
        return pinned_gate.pinned(PREFIX, "shellcheck", auditlib.SKILLS_ROOT)
    except SystemExit as exc:
        raise AuditFailed(str(exc.code)) from None


def parse_shellcheck(json1_text):
    """shellcheck `-f json1` output to findings rows. Pure."""
    try:
        comments = json.loads(json1_text)["comments"]
    except (ValueError, KeyError, TypeError) as exc:
        raise AuditFailed(f"shellcheck output is not json1: {exc!r}") from None
    rows = []
    for c in comments:
        code = f"SC{c['code']}"
        rows.append(
            auditlib.finding(
                "fix",
                c["file"],
                c["line"],
                "shellcheck",
                f"shellcheck {code} ({c['level']}) at {c['file']}:{c['line']}",
                c["message"],
                codes=[code],
            )
        )
    return rows


def run_shellcheck(binary, files, cwd):
    """Run `binary` over `files` (relative to `cwd`, at least one); rows, or
    `AuditFailed`."""
    try:
        r = subprocess.run(
            [binary, "--norc", "-S", "style", "-f", "json1", "--", *files],
            cwd=cwd,
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if k != "SHELLCHECK_OPTS"},
        )
    except OSError as exc:
        raise AuditFailed(f"shellcheck at {binary} could not start: {exc}") from None
    if r.returncode not in (0, 1):
        cause = (
            "could not process some of the files"
            if r.returncode == 2
            else "refused its options"
            if r.returncode == 3
            else "failed"
        )
        raise AuditFailed(
            f"shellcheck {cause} (exit {r.returncode}): {(r.stdout + r.stderr).strip()}"
        )
    return parse_shellcheck(r.stdout)


def _dollar_run(line, i):
    """How many `$` come right before `line[i]`: an odd run is `$$` (the pid)
    pairs and a lone `$`, so a `'` after it is an ordinary quote."""
    run = 0
    while run < i and line[i - run - 1] == "$":
        run += 1
    return run


def _code_part(line):
    """`line` with its comment cut off and quoted text blanked, so a `|` or a
    `set -e` inside a string or a comment is not read as shell. A command
    substitution `$(...)` inside double quotes is code and stays."""
    out, stack = [], []  # stack: '"', "'", or "(" for a $( ... ) being read as code
    i = 0
    while i < len(line):
        ch, top = line[i], stack[-1] if stack else None
        if top == "'":
            out.append(" ")
            if ch == "'":
                stack.pop()
        elif top == "$":  # inside `$'...'`: a backslash escapes the next character
            out.append(" ")
            if ch == "\\":
                out.append(" ")
                i += 1
            elif ch == "'":
                stack.pop()
        elif top == '"':
            if line.startswith("$(", i):
                stack.append("(")
                out.append("$(")
                i += 1
            else:
                out.append(" ")
                if ch == "\\":
                    out.append(" ")
                    i += 1
                elif ch == '"':
                    stack.pop()
        elif ch == "\\":  # an escaped character is no quote, `$` or operator
            out.append("  ")
            i += 1
        elif ch == "$" and line.startswith("$'", i) and _dollar_run(line, i) % 2 == 0:
            stack.append("$")
            out.append("  ")
            i += 1
        elif ch in "'\"":
            stack.append(ch)
            out.append(" ")
        elif top == "(" and ch == ")":
            stack.pop()
            out.append(ch)
        elif top == "(" and ch == "(":
            stack.append("(")
            out.append(ch)
        elif ch == "#" and not stack and (i == 0 or line[i - 1].isspace()):
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _is_pipeline(code):
    return re.search(r"(?<!\|)\|(?![|])", code) is not None


def scan_silences(file, text):
    """The silence rows for one shell file's `text`. Pure."""
    lines = text.splitlines()
    codes = [_code_part(line) for line in lines]
    errexit = bool(lines and SHEBANG_E.match(lines[0])) or any(
        ERREXIT.search(c) for c in codes
    )
    pipefail = any(PIPEFAIL.search(c) for c in codes)
    fired = {}
    if not errexit and any(c.strip() for c in codes):
        fired[1] = ["no-set-e"]
    for n, c in enumerate(codes, 1):
        hit = []
        if OR_TRUE.search(c):
            hit.append("or-true")
        if DEVNULL.search(c):
            hit.append("devnull-stderr")
        if not pipefail and _is_pipeline(c):
            hit.append("no-pipefail")
        if hit:
            fired.setdefault(n, []).extend(hit)
    rows = []
    for n, hit in sorted(fired.items()):
        category = min(hit, key=PRIORITY.index)
        rows.append(
            auditlib.finding(
                "fix",
                file,
                n,
                category,
                f"{category.replace('-', ' ')} at {file}:{n}",
                codes=sorted(hit),
            )
        )
    return rows


def shell_files(root):
    """Tracked shell files under `root`: a shell suffix, or a regular file with
    a shell shebang. A tracked path that is no regular file (a submodule, a
    file deleted from the tree, a broken link) is not shell; a regular file
    that cannot be read is `AuditFailed`."""
    suffixes = auditlib.LANGUAGES["Shell"]
    found = []
    for rel in auditlib.tracked_source(root):
        try:
            if rel.endswith(suffixes):
                is_shell = Path(root, rel).is_file()
            else:
                is_shell = auditlib.is_shell_script(Path(root, rel))
            if is_shell:
                found.append(rel)
        except OSError as exc:
            raise AuditFailed(
                f"cannot read {rel} to tell whether it is shell: {exc}"
            ) from None
    return found


def audit(root):
    files = shell_files(root)
    # shellcheck cannot parse bats; the silence scan still reads them.
    checked = [f for f in files if not f.endswith(".bats")]
    rows = run_shellcheck(pinned_shellcheck(), checked, root) if checked else []
    for rel in files:
        try:
            text = Path(root, rel).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise AuditFailed(f"cannot read {rel}: {exc}") from None
        rows += scan_silences(rel, text)
    return sorted(rows, key=lambda r: (r["file"], r["line"], r["category"]))


def main(argv):
    if len(argv) != 2:
        sys.exit("usage: shell_audit.py <root>")
    try:
        rows = audit(str(Path(argv[1]).resolve()))
    except AuditFailed as exc:
        sys.exit(f"{PREFIX}: shell pass failed: {exc}")
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
