#!/usr/bin/env python3
"""Find a CI step or local gate that downloads a tool on every run.

    audit.py <path>...      one `file:line: <reason>` per finding
    audit.py --run <repo>   findings-log rows (JSONL) for ci-downloads/SKILL.md

Both also report each quoted string that begins with a download command, apart
from the findings: after them under `quoted command, check by eye:`, or as
`check-by-eye` rows. No exit status follows from one.

A path is a workflow or action YAML file, a local gate file (gatefiles.py:
justfiles, `tests/*.sh`, hook scripts), or a folder whose `.github/workflows/`,
`.github/actions/`, local gate files and the files its declared seam names
(seamgates.py) are read. A seam file named on its own is read as no gate. A
folder's seam commands the audit could not read are printed after the
findings under `not checked:` (`--run`: `seam-unread` rows). Exit 0 clean, 1 on findings,
2 on input that cannot be read (a folder with nothing to read included, so
"nothing read" is never "clean"). `--run` exits 0 with its rows, 2 on
unreadable input with no rows, 3 on a repo with no `.github/`, no local
gate file and no declared seam.

What is a finding, and what passes, is ci-downloads/SKILL.md's to state.
"""

import itertools
import json
import re
import shlex
import sys
from pathlib import Path

import argvscan
import gatefiles
import seamgates
from shellscan import (
    ARGV_PROGRAMS,
    LOCAL_FINDINGS,
    LOCAL_ONLY_FINDINGS,
    downloads,
    quoted_commands,
)

BY_EYE_HEADING = "quoted command, check by eye:"
NOT_CHECKED_HEADING = "not checked (declared seam):"
PREFIX = "ci-download-ok"
MARKER = re.compile(rf"#\s*{re.escape(PREFIX)}(?![\w-])(?P<rest>.*)$")
# JavaScript has `//` comments too; in YAML and shell `//` is no comment.
CODE_MARKER = re.compile(rf"(?:#|//)\s*{re.escape(PREFIX)}(?![\w-])(?P<rest>.*)$")
CACHE_ACTION = re.compile(r"actions/cache(/restore)?@", re.IGNORECASE)
PLAYWRIGHT_CACHE = "ms-playwright"
# Bins a listed package provides, for a checkout with no lock file or
# node_modules that names them (a pnpm or yarn repo, a fresh clone).
KNOWN_BINS = {
    "typescript": ("tsc", "tsserver"),
    "@playwright/test": ("playwright",),
    "@biomejs/biome": ("biome",),
    "@angular/cli": ("ng",),
}
DEPENDENCY_KEYS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)


class Unreadable(Exception):
    """Input that could not be read or parsed; str() is `<path>: <why>`."""


# --- the YAML ----------------------------------------------------------------


def _get(node, *keys):
    """The value node at `keys` under a mapping node, or None."""
    import yaml

    for key in keys:
        if not isinstance(node, yaml.MappingNode):
            return None
        node = next((v for k, v in node.value if k.value == key), None)
    return node


def _text(node, *keys):
    node = _get(node, *keys)
    value = getattr(node, "value", None)
    return value if isinstance(value, str) else ""


def _items(node):
    value = getattr(node, "value", None)
    return value if isinstance(value, list) else []


def _step_lists(root):
    """`(steps, default working directory)` for each job and composite action."""
    top = _text(root, "defaults", "run", "working-directory")
    jobs = _get(root, "jobs")
    for _, job in _items(jobs):
        yield (
            _items(_get(job, "steps")),
            _text(job, "defaults", "run", "working-directory") or top,
        )
    yield _items(_get(root, "runs", "steps")), ""


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Unreadable(f"{path}: {e}") from None


def _json(path):
    try:
        data = json.loads(_read(path))
    except ValueError as e:
        raise Unreadable(f"{path}: not JSON: {e}") from None
    if not isinstance(data, dict):
        raise Unreadable(f"{path}: not a JSON object")
    return data


def _mapping(value, path, what):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Unreadable(f"{path}: {what} is not a JSON object")
    return value


def _provided(folder):
    """The names `npx` finds without fetching in `folder`: its package.json
    dependencies, and the bins the lock file or node_modules gives them."""
    manifest = folder / "package.json"
    if not manifest.is_file():
        return set()
    data = _json(manifest)
    names = {
        n for key in DEPENDENCY_KEYS for n in _mapping(data.get(key), manifest, key)
    }
    lock = folder / "package-lock.json"
    packages = _json(lock).get("packages") if lock.is_file() else None
    locked = _mapping(packages, lock, "`packages`")
    bins = set()
    for name in names:
        key = f"node_modules/{name}"
        if key in locked:
            entry = _mapping(locked[key], lock, f"`{key}`")
        else:
            installed = folder / key / "package.json"
            entry = _json(installed) if installed.is_file() else {}
        value = entry.get("bin")
        if isinstance(value, dict):
            bins.update(value)
        elif value:
            bins.add(name.split("/")[-1])
        bins.update(KNOWN_BINS.get(name, ()))
    return names | bins


def _listed(folders):
    """`listed()` for `downloads`: read only when a script calls `npx`."""
    return lambda: set().union(*map(_provided, folders))


def _repo_root(path):
    resolved = path.resolve()
    for parent in resolved.parents:
        if parent.name == ".github":
            return parent.parent
    return resolved.parent


def _markers(lines, pattern=MARKER):
    """`{line number: (has a reason, the line is only a comment)}`."""
    found = {}
    for number, text in enumerate(lines, 1):
        m = pattern.search(text)
        if m:
            rest = m.group("rest").strip()
            found[number] = (
                rest.startswith(":") and bool(rest[1:].strip()),
                text.lstrip().startswith(("#", "//")),
            )
    return found


def _allowed(markers, *lines):
    """True when a reasoned marker sits on one of `lines`, or alone on the
    line above one."""
    for line in lines:
        if markers.get(line, (False, False))[0]:
            return True
        if markers.get(line - 1) == (True, True):
            return True
    return False


def _parse(path):
    """`(root node, raw lines)` of a workflow or action file."""
    try:
        import yaml
    except ImportError as e:
        raise Unreadable(f"{path}: cannot parse without PyYAML: {e}") from None
    text = _read(path)
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as e:
        raise Unreadable(f"{path}: not YAML: {' '.join(str(e).split())}") from None
    if not isinstance(root, yaml.MappingNode):
        raise Unreadable(f"{path}: not a workflow or action: no top-level mapping")
    return root, text.split("\n")


def _on_cache_hit(step, caches):
    """True when the step's `if:` reads the `cache-hit` of a cache step."""
    condition = _text(step, "if")
    return any(
        i and re.search(rf"steps\.{re.escape(i)}\.outputs\.cache-hit\b", condition)
        for i in caches
    )


def _file_line(run, offset):
    """The 1-based file line of line `offset` of a `run:` value. Only a
    literal block keeps the script's lines; a folded one reports its first."""
    if run.style == "|":
        return run.start_mark.line + 2 + offset
    return run.start_mark.line + (2 if run.style == ">" else 1)


def _step_findings(step, caches, folders, markers, scan):
    """What `scan` finds in one step's `run:`."""
    run = _get(step, "run")
    if run is None or not isinstance(run.value, str) or _on_cache_hit(step, caches):
        return
    run_key = next(k for k, _ in step.value if k.value == "run")
    cached_browser = any(PLAYWRIGHT_CACHE in p for p in caches.values())

    for offset, category, reason in scan(run.value, _listed(folders)):
        if category in LOCAL_ONLY_FINDINGS:
            continue
        # `install-deps` is apt packages, which no cache restores: it passes
        # beside a cached browser.
        if category == "playwright-install-deps" and cached_browser:
            continue
        line = _file_line(run, offset)
        starts = (step.start_mark.line + 1, run_key.start_mark.line + 1)
        if not _allowed(markers, line, *starts):
            yield line, category, reason


def _bare_markers(markers):
    bare = f"`# {PREFIX}` gives no reason: write `# {PREFIX}: <reason>`"
    return [
        (line, "bare-allow-marker", bare)
        for line, (reasoned, _) in markers.items()
        if not reasoned
    ]


def _gate_findings(path, scan, bare):
    """What `scan` finds in one local gate file, and a bare marker if `bare`."""
    lines = _read(path).split("\n")
    markers = _markers(lines)
    findings = _bare_markers(markers) if bare else []
    listed = _listed(gatefiles.ancestors(path))
    for start, script in gatefiles.scripts(path, lines):
        for offset, category, reason in scan(script, listed):
            line = start + offset
            if category in LOCAL_FINDINGS and not _allowed(markers, line):
                findings.append((line, category, reason))
    return sorted(findings)


def _code_findings(path, bare):
    """`[(line, category, text), ...]` for the argument lists of one test or
    script file (`execFileSync('uv', [...])`): findings when `bare`, else the
    lists that name a program only by a variable, for a reader to decide. A
    quoted string is a shell idea: none is listed here. Nor is a bare marker
    reported: a test quotes the marker as often as it carries one."""
    markers = _markers(_read(path).split("\n"), CODE_MARKER)
    listed = _listed(gatefiles.ancestors(path))
    found = []
    for line, script in argvscan.commands(_read(path)):
        for _, category, reason in downloads(script, listed):
            if category not in LOCAL_FINDINGS or _allowed(markers, line):
                continue
            unknown = argvscan.PLACEHOLDER in reason
            if unknown != bare:
                found.append((line, category, script if unknown else reason))
        # `uv [...BASE_FROM_ANOTHER_FILE, ...]`: what runs is unknown.
        words = shlex.split(script)
        if (
            not bare
            and all(f[0] != line for f in found)
            and not _allowed(markers, line)
            and words[0].rsplit("/", 1)[-1] in ARGV_PROGRAMS
            and words[1:2] == [argvscan.PLACEHOLDER]
        ):
            found.append((line, "argument-list", script))
    return sorted(found)


def check_file(path, seam=()):
    """`[(line, category, reason), ...]` for one file. `seam` is the files the
    repo's declared seam names (seamgates.py): only those are read beyond
    `gatefiles.is_gate`, so the hook, which names no seam, agrees with this
    on every other file."""
    return _scan_file(path, downloads, True, seam)


def check_by_eye(path, seam=()):
    """`[(line, category, string), ...]`: the quoted strings of one file that
    begin with a download command, and in a seam's test or script file the
    argument lists that name a program only by a variable. Not findings; no
    bare marker is one here."""
    return _scan_file(path, quoted_commands, False, seam)


def _scan_file(path, scan, bare, seam=()):
    """What `scan` yields for one file, and its bare markers if `bare`."""
    if gatefiles.is_gate(path) or (
        path in seam and path.suffix in gatefiles.SHELL_SUFFIXES
    ):
        return _gate_findings(path, scan, bare)
    if path in seam and path.suffix in argvscan.CODE_SUFFIXES:
        return _code_findings(path, bare)
    if path.suffix not in (".yml", ".yaml"):
        raise Unreadable(f"{path}: not a workflow, action or local gate file")
    root, lines = _parse(path)
    markers = _markers(lines)
    findings = _bare_markers(markers) if bare else []
    repo = _repo_root(path)
    for steps, default_dir in _step_lists(root):
        caches = {}  # id -> cached paths, for the cache steps seen so far
        for step in steps:
            if CACHE_ACTION.match(_text(step, "uses")):
                caches[_text(step, "id")] = _text(step, "with", "path")
            folder = _text(step, "working-directory") or default_dir
            folders = [repo] + ([repo / folder] if folder and "$" not in folder else [])
            findings.extend(_step_findings(step, caches, folders, markers, scan))
    return sorted(findings)


def _runs_in_ci(path):
    """True for the YAML GitHub runs steps from: a workflow, or an action's
    own `action.yml`, outside any installed package."""
    parts = path.resolve().parts
    if "node_modules" in parts or path.suffix not in (".yml", ".yaml"):
        return False
    pairs = list(itertools.pairwise(parts))
    if (".github", "workflows") in pairs:
        return True
    return (".github", "actions") in pairs and path.stem == "action"


def _files(path):
    """The files `path` names: itself, or a folder's workflow and action YAML
    and local gate files."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise Unreadable(f"{path}: no such file or folder")
    github = path / ".github"
    if not github.is_dir():
        github = path  # `.github` itself, or a folder under it
    ci = [f for f in github.rglob("*") if f.is_file() and _runs_in_ci(f)]
    return sorted(set(ci) | set(gatefiles.walk(path)) | _seam_files(path))


def _seam_files(path):
    return set(seamgates.read(path).files) if path.is_dir() else set()


def targets(path):
    """`_files`, refusing a folder with nothing to read."""
    files = _files(path)
    if not files:
        raise Unreadable(f"{path}: no workflow, action or local gate file to read")
    return files


def run_audit(repo):
    """Exit status of `--run`: the rows go to stdout only when every file read."""
    if not repo.is_dir():
        print(f"ci-downloads: {repo}: no such folder", file=sys.stderr)
        return 2
    rows = []
    try:
        files = _files(repo)
        seam = seamgates.read(repo)
        if not files and not seam.declared and not (repo / ".github").is_dir():
            print("not applicable: no .github/ or local gate file")
            return 3
        rows.extend(
            {
                "bucket": "check-by-eye",
                "file": "AGENTS.md",
                "line": 0,
                "category": "seam-unread",
                "summary": f"not checked: {why}",
                "failure": "a download in what the seam runs is not seen, so no finding is not a clean result",
            }
            for why in seam.unread
        )
        for path in files:
            for line, category, reason in check_file(path, seam.files):
                rows.append(
                    {
                        "bucket": "unguarded",
                        "file": path.relative_to(repo).as_posix(),
                        "line": line,
                        "category": category,
                        "summary": reason,
                        "failure": "a rate limit or an outage at the download's host fails the check",
                    }
                )
            for line, _, text in check_by_eye(path, seam.files):
                rows.append(
                    {
                        "bucket": "check-by-eye",
                        "file": path.relative_to(repo).as_posix(),
                        "line": line,
                        "category": "quoted-command",
                        "summary": " ".join(text.split()),
                        "failure": "if the string runs, it downloads on every run and fails the check on a rate limit or an outage at the host",
                    }
                )
    except Unreadable as e:
        print(f"ci-downloads: {e}", file=sys.stderr)
        return 2
    for row in rows:
        print(json.dumps(row))
    return 0


def main(argv):
    args = argv[1:]
    if args[:1] == ["--run"] and len(args) == 2:
        return run_audit(Path(args[1]))
    if not args or args[0].startswith("-"):
        print("usage: audit.py <path>... | --run <repo>", file=sys.stderr)
        return 2
    status = 0
    by_eye = []
    unread = []
    for name in args:
        try:
            seam = _seam_files(Path(name))
            if Path(name).is_dir():
                unread += [
                    f"{name}: {why}" for why in seamgates.read(Path(name)).unread
                ]
            for path in targets(Path(name)):
                for line, _, reason in check_file(path, seam):
                    print(f"{path}:{line}: {reason}")
                    status = max(status, 1)
                for line, _, text in check_by_eye(path, seam):
                    by_eye.append(f"{path}:{line}: {' '.join(text.split())}")
        except Unreadable as e:
            print(f"ci-downloads: {e}", file=sys.stderr)
            status = 2
    if unread:
        print(NOT_CHECKED_HEADING)
        print(*unread, sep="\n")
    if by_eye:
        # Not findings: no exit status and no `--run` row follows from these.
        print(BY_EYE_HEADING)
        print(*by_eye, sep="\n")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))
