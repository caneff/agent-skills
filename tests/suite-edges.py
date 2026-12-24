#!/usr/bin/env python3
"""Which suites `tests/all.sh --changed` keeps, from the files a diff changed.

    suite-edges.py --select --suites "<label> ..." [--base <rev>]
                             changed paths on stdin
    suite-edges.py --edges   every file edge, with its source line

`--select` reads the changed paths from stdin (NUL- or newline-separated) and
prints exactly one line, a verdict word, a tab and a list whose words are a
top-level directory (every suite under it), one suite's label, or a label after a
`-`, which its directory does not bring in:

    full<TAB>               run the whole seam; the reason is on stderr
    dirs<TAB>a b/x_test.py  run those (+ tests/ + repo-wide)
    prose<TAB>b/x_test.py   Markdown, and nothing in a directory with suites:
                            run the prose checks and those (+ repo-wide)
    wide<TAB>b/x_test.py    the same with no Markdown: run those (+ repo-wide)

The verdict word is the answer. An empty list after `dirs` means an
empty diff, so a caller that gets no verdict line, a word it does not know, or
a non-zero exit has no answer and must run the full seam (`all.sh` does).

The seam widens to `full` when the diff cannot be pinned to what owns it: the
runner changed (`RUNNER`: `tests/all.sh`, this file and the modules it loads), a
file at the repo root that is not Markdown, or, in a directory with suites, a file
type this finder does not know. A file with no extension is known by its `#!`
line, and once deleted needs none.

With `--base <rev>`, a file whose change in `<rev>...HEAD` is comment lines alone
(`tests/comment_only.py`) counts as unchanged; a diff of nothing else is `wide`
with an empty list. The suites in `SLOW` are held to their own folder and edges.

**Edges are between files, not directories.** An edge `F -> T` means tracked
source file `F` (`SCANNED`, or a `#!` line naming one of those languages) has
a line, with comments, docstrings and commit-message lines removed, that
reaches tracked file `T` in another directory: a `sys.path`, `..`, `parent`,
`__file__`, `source` / `.`, `pardir`, `include_str`, `importlib` or
root-variable (`ROOT`, `root`) line where the directory appears as a path
segment or a component of a path built in code (`PATH_SEGMENT`, `BUILT_PATH`)
on that line or the two after it (a call split over lines). What follows the
directory (`X/sub/file.py`, `"X" / "file.py"`) names the target file or the
files under it; a directory named with nothing after it is every file under it,
except for a `.py` source that puts the directory on `sys.path`, which reaches
only the modules it imports from there. An `import` is an edge
too, so a change reaches a module's importers by chaining: to the module beside
the importer, else to every tracked module of that name, since the `sys.path`
line that finds it may be another file's. Python written inside a shell file
imports the same way, and a file name written in source names every file so
called under its own top-level directory. In a test file
(`*_test.py`, `conftest.py`) an `import` whose module sits in a folder of
`pyproject.toml`'s pytest `pythonpath` is an edge as well (#2848), and so is each
`conftest.py` above it, which pytest loads unasked. A changed path git no longer
tracks is a target like any other: what still names it is what its removal breaks.

A changed file is run for by every suite of its own top-level directory, and in
other directories by the suites in its reverse closure: those that (transitively)
reach it (#3135). A crate's or a mod's suite is in the closure when any file under
it is. A file in the closure that no suite of its own directory is seen to reach
stands for one this finder cannot link to it, so it keeps every suite there. The
closure does not pass *through* a suite reached only as part of a whole directory
(`"..", "X"`): what reads that directory sees the suite's text, which another
file's change leaves alone, and the suite itself is in the closure. The rules
over-match by design: an extra edge only widens the run, a missing one is the
miss this exists to close.
"""

import os
import posixpath
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

from comment_only import comment_only
from edge_sources import (
    C_LIKE,
    imported_modules,
    language,
    shell_imports,
    source_lines,
)

# A directory is reached as a path segment (`X/`, or `../X"` ending a path) or as
# a quoted word that is a component of a path built in code (`"..", "X"`,
# `ROOT / "X"`). A bare quoted word alone (`"landed"`) names nothing: dictionary
# keys and prose are full of directory-like words. `docs/research/` names `docs`,
# not `research`, hence the delimiters before the name.
PATH_SEGMENT = r"(?:(?:^|[\s\"'(=,:])|\.\./|(?:root|ROOT|here|HERE|[})\"'])/)%s(?:/|(?<=\.\./%s)[\"'\s])"
BUILT_PATH = r"(?:(?:[\"']\.\.[\"']|pardir)\s*,\s*[\"']%s[\"']|/\s*[\"']%s[\"']|[\"']%s[\"']\s*/)"
# Further quoted components of a built path: `/ "sub" / "f.py"`, `, "sub", "f.py"`.
BUILT_MORE = re.compile(r"\s*[,/]\s*[\"']([^\"']*)[\"']")
HINT = re.compile(
    r"sys\.path|pardir|\.\.|\bparents?\b(?!=)|__file__|include_str|importlib|\bsource\b|^\s*\.\s|ROOT|root\b"
)
SCANNED = (".py", ".sh", ".rs", *C_LIKE)
# Types this finder knows: the scanned sources, prose and data. Anything else
# (an image, a binary, a file with neither an extension nor a `#!` line)
# cannot be placed, so in a directory with suites it runs the full seam.
KNOWN = (
    *SCANNED,
    ".md",
    ".toml",
    ".lock",
    ".json",
    ".jsonl",
    ".txt",
    ".yml",
    ".yaml",
    ".html",
    ".css",
    ".svg",
    ".csv",
)
# The script `tests/all.sh` runs a suite of this name through.
LANES = {".test.mjs": "tests/lane-node.sh", "/Cargo.toml": "tests/lane-cargo.sh"}
SPAN = 3  # a hint line and the two after it (a call split over lines)
RUNNER = (
    "tests/all.sh",
    "tests/suite-edges.py",
    "tests/edge_sources.py",
    "tests/comment_only.py",
)
# The costliest suites (#3244): each runs only for a change in its own folder or on
# its edges, never for its top-level directory or a chain passing through `tests/`.
SLOW = (
    "flow/lane/Cargo.toml",
    "drain/drain_spec_test.py",
    "flow/install.test.sh",
)
CREATES = re.compile(
    r"\bmkdir|makedirs|mktemp"
)  # a line that makes the directory it names is building a fixture
WORD = re.compile(r"[\w.\-]+\.[A-Za-z]\w*")  # a file name as it is written in source
SCRIPT = re.compile(r"[/\"']([\w\-]+)")  # where source names a file with no extension
TAIL = re.compile(r"[^\s\"'`),;:(<>|&]*")
VARIABLE = re.compile(r"[$*{%?]")


class ScanError(Exception):
    """A tracked file could not be read: the scan has no answer."""


def tracked():
    out = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, check=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def script_language(path):
    """The language of a file with no extension, from its `#!` line; `` for one
    without, and for a path that is no file (deleted, a dangling link)."""
    if posixpath.splitext(path)[1] or not Path(path).is_file():
        return ""
    try:
        with Path(path).open(encoding="utf-8", errors="replace") as f:
            return language(path, f.readline())
    except OSError as exc:
        raise ScanError(f"cannot read {path}: {exc}") from exc


def is_script(path):
    """A file with no extension that can be placed: a script, or one the change
    deleted, which only what still names it can miss."""
    gone = not posixpath.splitext(path)[1] and not os.path.lexists(path)
    return gone or bool(script_language(path))


# ---- what a reaching line names ---------------------------------------------


def reaches(span, top):
    name = re.escape(top)
    return bool(
        re.search(PATH_SEGMENT % (name, name), span)
        or re.search(BUILT_PATH % (name, name, name), span)
    )


def tails(span, top):
    """What follows `top` at each place `span` reaches it: `sub/file.py` for
    `top/sub/file.py` or `"top" / "sub" / "file.py"`, `` for the bare directory."""
    name = re.escape(top)
    found = [
        TAIL.match(span, m.end()).group(0) if span[m.end() - 1] == "/" else ""
        for m in re.finditer(PATH_SEGMENT % (name, name), span)
    ]
    for m in re.finditer(BUILT_PATH % (name, name, name), span):
        parts, pos = [], m.end()
        while True:
            more = BUILT_MORE.match(span, pos)
            if not more:
                break
            parts.append(more.group(1))
            pos = more.end()
        found.append("/".join(p.strip("/") for p in parts if p))
    return found


def resolve(top, tail, by_top):
    """The tracked files under `top` that a reference with this tail names: the
    file, the files under that directory, or those a variable part could name.
    A bare directory (no tail) is every file under it. A tail that names
    nothing tracked names nothing: a file a test writes into a scratch tree, or
    a path inside a fixture repository, is not this repo's file."""
    files = by_top.get(top, [])
    tail = VARIABLE.split(tail, 1)[0]
    if not tail:
        return files
    want = f"{top}/{tail}"
    return [f for f in files if f.startswith(want)]


def is_test_file(path):
    name = path.rsplit("/", 1)[-1]
    return name == "conftest.py" or name.endswith("_test.py")


def pytest_pythonpath():
    """The folders pytest puts on `sys.path` for every test, `/`-terminated
    (the repo root is ``). No `pyproject.toml` is none; one that does not
    read is no answer."""
    try:
        with Path("pyproject.toml").open("rb") as f:
            data = tomllib.load(f)
        value = data.get("tool", {}).get("pytest", {}).get("ini_options", {})
        value = value.get("pythonpath", [])
        value = value.split() if isinstance(value, str) else value
        folders = [posixpath.normpath(v) for v in value]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ScanError(f"cannot read pythonpath from pyproject.toml: {exc}") from exc
    return ["" if d == "." else f"{d}/" for d in folders]


def scan(files, gone=()):
    """`(edges, unnamed)`: `edges[src] = {target file: source line}`, and the
    `(src, target)` pairs where src reaches target only as part of a directory.
    `gone` are changed paths git no longer tracks: targets, never sources.
    Raises ScanError."""
    known = [*files, *gone]
    known_set = set(known)
    by_top = {}
    for p in known:
        if "/" in p:
            by_top.setdefault(p.split("/", 1)[0], []).append(p)
    tops = set(by_top)
    by_name = {}
    for p in known:
        by_name.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    scripts = {p: kind for p in files if (kind := script_language(p))}
    edges, unnamed = {}, set()
    on_pytest_path = pytest_pythonpath()

    def add(src, target, why, named=True):
        if target == src:
            return
        if named:
            unnamed.discard((src, target))
        elif target not in edges.get(src, {}):
            unnamed.add((src, target))
        edges.setdefault(src, {})[target] = why

    for path in files:
        for suffix, lane in LANES.items():
            if path.endswith(suffix) and lane in known_set:
                add(path, lane, f"{path}: tests/all.sh runs it through {lane}")
        if not path.endswith(SCANNED) and path not in scripts:
            continue
        kind = scripts.get(path) or posixpath.splitext(path)[1]
        home = path.split("/", 1)[0] if "/" in path else ""
        try:
            with Path(path).open(encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as exc:
            raise ScanError(f"cannot read {path}: {exc}") from exc
        lines = source_lines(path, text)
        here = path.rsplit("/", 1)[0] + "/" if home else ""
        bases = [here, *(on_pytest_path if is_test_file(path) else ())]
        imports = set()
        if kind == ".py":
            imports = imported_modules(text) or set()
        elif kind == ".sh":
            imports = shell_imports("\n".join(lines))
        for mod in imports:
            stem = mod.replace(".", "/")
            forms = (f"{stem}.py", f"{stem}/__init__.py")
            near = [b + form for b in bases for form in forms if b + form in known_set]
            # Another file's `sys.path` line may be what finds it, so a module
            # that is not beside its importer is every tracked one of the name.
            far = (
                f
                for form in forms
                for f in by_name.get(form.rsplit("/", 1)[-1], ())
                if f"/{f}".endswith(f"/{form}")
            )
            for cand in near or far:
                add(path, cand, f"{path}: import {mod}")
        if is_test_file(path):
            for folder in Path(path).parents:
                conftest = (folder / "conftest.py").as_posix()
                if conftest in known_set:
                    add(path, conftest, f"{path}: pytest loads {conftest}")
        if home:
            # A file named in source is read or run by it: any of that name under
            # the same top-level directory, wherever a variable puts the folder.
            code = "\n".join(lines)
            named = [(w, by_name.get(w, ())) for w in set(WORD.findall(code))]
            named += [
                (w, [p for p in by_name.get(w, ()) if p in scripts or p in gone])
                for w in set(SCRIPT.findall(code))
            ]
            for word, cands in named:
                for cand in cands:
                    if cand.startswith(f"{home}/") and cand != path:
                        add(path, cand, f"{path}: names {word}")
        for i, line in enumerate(lines):
            if not HINT.search(line):
                continue
            builds = CREATES.search(line)
            span = "\n".join(lines[i : i + SPAN])
            for top in tops - {home}:
                if top not in span or not reaches(
                    span, top
                ):  # the substring test is the cheap half
                    continue
                for tail in tails(span, top):
                    if (
                        builds and not tail
                    ):  # `root / "tests").mkdir(...)` builds a fixture, it loads nothing
                        continue
                    targets = resolve(top, tail, by_top)
                    if imports and "sys.path" in span:
                        # A directory put on sys.path is reached through what the
                        # file imports from it, not through every file in it.
                        reached = edges.get(path, {})
                        targets = [f for f in targets if f in reached] or targets
                    for t in targets:
                        why = f"{path}:{i + 1}: {line.strip()[:100]}"
                        add(path, t, why, named=t == f"{top}/{tail}")
    return edges, unnamed


# ---- selection --------------------------------------------------------------


def closure(changed, back, unnamed, suites, barred=()):
    """The changed files plus every file that transitively reaches one, not
    passing through a suite reached only as part of a directory, nor through an
    unchanged file under a `barred` prefix. `back` is the edges reversed."""
    kept = set(changed)
    work = list(kept)
    while work:
        f = work.pop()
        if barred and f not in changed and f.startswith(barred):
            continue
        for src in back.get(f, ()):
            if src in kept or (
                f in suites and f not in changed and (src, f) in unnamed
            ):
                continue
            kept.add(src)
            work.append(src)
    return kept


def suites_in(kept, suites):
    """The suites whose own file is in `kept`, or whose folder holds a kept file
    when the suite is a crate (labelled by its `Cargo.toml`) or a mod (by its folder)."""
    folders = {str(d) for f in kept for d in Path(f).parents}
    return {s for s in suites if s in kept or s.removesuffix("/Cargo.toml") in folders}


def select(paths, suites, edges, unnamed):
    """`(verdict, words, notes)` for the changed `paths`; the words are the module
    docstring's: a directory, a suite's label, or `-` and a held-back one."""
    suite_dirs = {s.split("/", 1)[0] for s in suites if "/" in s}
    notes, direct = [], set()
    for p in paths:
        top = p.split("/", 1)[0]
        if p in RUNNER:
            return (
                "full",
                [],
                [
                    f"{p} itself changed (the runner and the edge finder pick every other selection)"
                ],
            )
        if "/" not in p and not p.endswith(".md"):
            return (
                "full",
                [],
                [f"{p} is at the repo root, which no directory of suites owns"],
            )
        if top in suite_dirs:
            if not p.endswith(KNOWN) and not is_script(p):
                return "full", [], [f"{p} is a file type the selector does not know"]
            direct.add(top)
    if not paths:
        return "dirs", [], notes
    back = {}
    for src, targets in edges.items():
        for t in targets:
            back.setdefault(t, set()).add(src)
    kept = closure(paths, back, unnamed, suites)
    beyond = suites_in(kept, suites)
    for f in kept:
        top = f.split("/", 1)[0]
        if top not in suite_dirs - direct:
            continue
        own = {s for s in suites if s.startswith(f"{top}/")}
        if not suites_in(closure([f], back, unnamed, suites), own):
            beyond |= own
    near = suites_in(closure(paths, back, unnamed, suites, ("tests/",)), suites)
    idle = {
        s
        for s in suites.intersection(SLOW) - near
        if not any(p.startswith(f"{posixpath.dirname(s)}/") for p in paths)
    }
    beyond -= idle
    if not direct:
        prose = any(p.endswith(".md") for p in paths)
        return "prose" if prose else "wide", sorted(beyond), notes
    # A `dirs` run keeps every suite under tests/ anyway.
    beyond = {s for s in beyond if s.split("/", 1)[0] not in direct | {"tests"}}
    if beyond:
        per_dir = Counter(s.split("/", 1)[0] for s in beyond)
        notes.append(
            f"cross-directory edges widen {' '.join(sorted(direct)) or 'nothing'} to: "
            + ", ".join(f"{d} ({n})" for d, n in sorted(per_dir.items()))
        )
    held = {f"-{s}" for s in idle if s.split("/", 1)[0] in direct}
    return "dirs", sorted(direct | beyond | held), notes


def read_paths(data):
    sep = "\0" if "\0" in data else "\n"
    return [p for p in data.split(sep) if p]


def main(argv):
    try:
        if argv[:1] == ["--edges"]:
            edges, _ = scan(tracked())
            for src in sorted(edges):
                for t, why in sorted(edges[src].items()):
                    print(f"{src} -> {t}\t{why}")
            return 0
        if argv[:2] == ["--select", "--suites"] and (
            len(argv) == 3 or (len(argv) == 5 and argv[3] == "--base")
        ):
            paths, files = read_paths(sys.stdin.read()), tracked()
            if len(argv) == 5 and paths:
                comments = comment_only(argv[4], paths)
                paths = [p for p in paths if p not in comments]
                if comments:
                    print(
                        f"only comments changed: {' '.join(sorted(comments))}",
                        file=sys.stderr,
                    )
                if not paths:
                    print("wide\t")
                    return 0
            edges, unnamed = scan(files, sorted(set(paths) - set(files)))
            verdict, words, notes = select(paths, set(argv[2].split()), edges, unnamed)
            for note in notes:
                print(
                    ("full suite: " if verdict == "full" else "") + note,
                    file=sys.stderr,
                )
            print(f"{verdict}\t{' '.join(words)}")
            return 0
    except (ScanError, subprocess.CalledProcessError, OSError) as exc:
        print(f"suite-edges.py: {exc}", file=sys.stderr)
        return 2
    print(__doc__.split("\n\n")[0], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
