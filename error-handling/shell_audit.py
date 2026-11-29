#!/usr/bin/env python3
"""Pass one of error-handling for shell: shellcheck rows plus a silence scan.

`shell_audit.py <root>` prints one findings row per line of JSON, for every
shell file git tracks under `root`. Two sources feed it:

- shellcheck (the `shellcheck-py` the skills lockfile pins, never a binary on
  PATH) at every severity, via `-f json1`. `ERROR_HANDLING_SHELLCHECK` names
  another binary for the tests.
- a text scan for the silences shellcheck does not flag: `|| true` and
  `|| :` (`or-true`), `2>/dev/null` (`devnull-stderr`), a script with no
  `set -e` or equivalent (`no-set-e`, reported at line 1), and a pipeline in a
  script with no `pipefail` (`no-pipefail`).

Every row starts `bucket: fix`; the judgment pass in SKILL.md reassigns it.
The scan is a candidate list: it reads lines, not a shell grammar, so a heredoc
body or a `case` pattern `a|b)` can raise a row the judgment pass dismisses.

A shellcheck that cannot run, or whose output is not what `-f json1` prints,
raises `AuditFailed` and the CLI exits non-zero with no rows on stdout: a
failed audit is never an empty findings list (defect class 1)."""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "all-audits", "harness"))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import auditlib
import pinned_gate

PREFIX = "error-handling"
SHEBANG = re.compile(rb"#!\s*(?:/\S*/env\s+(?:-S\s+)?|/\S*/)(?:ba|da|k)?sh(?:\s|$)")
ERREXIT = re.compile(r"(?:^|\s)set\s+(?:-[a-zA-Z]*e|(?:\S+\s+)*-o\s+errexit)")
SHEBANG_E = re.compile(r"^#!\s*\S*sh\s+-[a-zA-Z]*e")
PIPEFAIL = re.compile(r"\bset\b.*\bpipefail\b")
OR_TRUE = re.compile(r"\|\|\s*(?:true|:)\s*(?:;|$|\))")
DEVNULL = re.compile(r"2>\s*/dev/null")
PRIORITY = ["or-true", "devnull-stderr", "no-pipefail", "no-set-e"]


class AuditFailed(RuntimeError):
    """The audit could not run, so it has no findings to report."""


def pinned_shellcheck():
    override = os.environ.get("ERROR_HANDLING_SHELLCHECK")
    return override or pinned_gate.pinned(PREFIX, "shellcheck", auditlib.SKILLS_ROOT)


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
    """Run `binary` over `files` (relative to `cwd`); rows, or `AuditFailed`."""
    if not files:
        return []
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
        raise AuditFailed(
            f"shellcheck did not run (exit {r.returncode}): {(r.stdout + r.stderr).strip()}"
        )
    return parse_shellcheck(r.stdout)


def _code_part(line):
    """`line` with its comment cut off and quoted text blanked, so a `|` or a
    `set -e` inside a string or a comment is not read as shell."""
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            out.append(" ")
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            out.append(" ")
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        else:
            out.append(ch)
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
    """Tracked shell files under `root`: a shell suffix or a shell shebang."""
    suffixes = auditlib.LANGUAGES["Shell"]
    found = []
    for rel in auditlib.tracked_source(root):
        path = os.path.join(root, rel)
        if rel.endswith(suffixes):
            found.append(rel)
            continue
        try:
            with open(path, "rb") as f:
                first = f.readline(200)
        except OSError as exc:
            raise AuditFailed(
                f"cannot read {rel} to tell whether it is shell: {exc}"
            ) from None
        if SHEBANG.match(first):
            found.append(rel)
    return found


def audit(root):
    files = shell_files(root)
    rows = []
    # shellcheck cannot parse bats; the silence scan still reads them.
    rows += run_shellcheck(
        pinned_shellcheck() if files else "",
        [f for f in files if not f.endswith(".bats")],
        root,
    )
    for rel in files:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as f:
            rows += scan_silences(rel, f.read())
    return sorted(rows, key=lambda r: (r["file"], r["line"], r["category"]))


def main(argv):
    if len(argv) != 2:
        sys.exit("usage: shell_audit.py <root>")
    try:
        rows = audit(os.path.abspath(argv[1]))
    except AuditFailed as exc:
        sys.exit(f"{PREFIX}: shell pass failed: {exc}")
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
