#!/usr/bin/env python3
"""Verify Markdown path references name files that still exist.

The grammar this enforces is written down in docs/agents/path-references.md.
"""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(
    os.environ.get("PATH_REFERENCES_ROOT", Path(__file__).resolve().parent.parent)
).resolve()

# Reuse the section-reference check's fence and code-span readers: one reading
# of what is prose and what is code, not two.
_spec = importlib.util.spec_from_file_location(
    "check_section_references", Path(__file__).with_name("check-section-references.py")
)
_sections = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sections)

# Never read as a source (docs/agents/path-references.md): dated records.
EXEMPT_PREFIXES = ("docs/research/", "docs/adr/", "tests/fixtures/")
EXEMPT_FILES = ("docs/agents/friction-log.md", "docs/agents/ablations.md")
# A path-shaped span has a slash, no whitespace and none of these characters:
# glob, placeholder and shell-expansion marks put the span out of scope.
OUT_OF_SCOPE_CHARS = re.compile(r"[\s*?\[\]{}<>$|=,;()\\\"']")
LOCATOR = re.compile(r"(?::\d+(?:-\d+)?|#[\w.-]+)$")
FILE_NAME = re.compile(r"\.\w+$")
LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def tracked() -> set[str]:
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT, text=True)
    return {name for name in output.split("\0") if name}


def ever_top_level() -> set[str]:
    """Every top-level entry this repo has or once had: the first segment of
    each path a commit reachable from HEAD added. A git that cannot read the
    history raises, so the check fails rather than reading too little."""
    output = subprocess.check_output(
        [
            "git",
            "log",
            "--format=",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-filter=A",
            "HEAD",
        ],
        cwd=ROOT,
        text=True,
    )
    return {name.strip("\n").split("/", 1)[0] for name in output.split("\0")} - {""}


def tracked_markdown(files: set[str]) -> list[str]:
    return sorted(
        name
        for name in files
        if name.endswith(".md")
        and not name.startswith(EXEMPT_PREFIXES)
        and name not in EXEMPT_FILES
    )


def path_candidate(span: str) -> str | None:
    """The repo-relative path a backticked span names, or None when the span
    is not path-shaped or is out of scope."""
    if "/" not in span or OUT_OF_SCOPE_CHARS.search(span) or "://" in span:
        return None
    if span.startswith(("/", "-", "./", "../")) or "..." in span:
        return None
    path = LOCATOR.sub("", span.rstrip(".:"))
    # A name without an extension and without a trailing slash is as likely a
    # branch ("origin/main") or another repo ("owner/name") as a directory.
    if not path.endswith("/") and not FILE_NAME.search(path.rsplit("/", 1)[-1]):
        return None
    return path


def exists(joined: str, files: set[str]) -> bool:
    return joined in files or any(name.startswith(joined + "/") for name in files)


def resolves(source: str, path: str, files: set[str], history: set[str]) -> bool | None:
    """Whether the path exists, or None when it is not rooted in this repo:
    its first segment is no tracked entry beside the source or at the root,
    nor a top-level entry the history ever held, so it names another repo, a
    runtime directory or an example."""
    rooted = False
    for base in (Path(source).parent, Path()):
        first = os.path.normpath(base / path.split("/", 1)[0])
        if first != "." and (exists(first, files) or first in history):
            rooted = True
            if exists(os.path.normpath(base / path.rstrip("/")), files):
                return True
    return False if rooted else None


def link_target(raw: str) -> str | None:
    if re.match(r"^([A-Za-z][A-Za-z0-9+.-]*:|#|/|~)", raw) or OUT_OF_SCOPE_CHARS.search(
        raw
    ):
        return None
    return raw.split("#", 1)[0] or None


def check_file(source: str, files: set[str], history: set[str]) -> list[str]:
    lines = (ROOT / source).read_text().splitlines()
    prose = _sections.prose_lines(lines)
    problems = []
    for number, line in enumerate(lines, 1):
        if not prose[number - 1]:
            continue
        for start, end in _sections.code_spans(line):
            path = path_candidate(line[start:end])
            if path and resolves(source, path, files, history) is False:
                problems.append(f"{source}:{number}: dead path `{line[start:end]}`")
        # A link written inside a code span is an example, not a link.
        bare = line
        for start, end in reversed(_sections.code_spans(line)):
            bare = bare[:start] + " " * (end - start) + bare[end:]
        for match in LINK.finditer(bare):
            target = link_target(match.group(1))
            if target is None:
                continue
            joined = os.path.normpath(Path(source).parent / target.rstrip("/"))
            if not exists(joined, files):
                problems.append(f"{source}:{number}: dead link ({match.group(1)})")
    return problems


def main() -> int:
    files = tracked()
    history = ever_top_level()
    problems = [
        p
        for source in tracked_markdown(files)
        for p in check_file(source, files, history)
    ]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
