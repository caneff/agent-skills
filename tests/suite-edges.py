#!/usr/bin/env python3
"""Which suites `tests/all.sh --changed` keeps, from the files a diff changed.

    suite-edges.py --select --suites "<label> ..."   changed paths on stdin
    suite-edges.py --edges                           every file edge, with its source line

`--select` reads the changed paths from stdin (NUL- or newline-separated) and
prints exactly one line, a verdict word, a tab and a list whose words are a
top-level directory (every suite under it) or one suite's label:

    full<TAB>               run the whole seam; the reason is on stderr
    dirs<TAB>a b/x_test.py  run those (+ tests/ + repo-wide)
    prose<TAB>b/x_test.py   a Markdown-only diff in directories with no suites:
                            run the prose checks and those

The verdict word is the answer. An empty list after `dirs` means an
empty diff, so a caller that gets no verdict line, a word it does not know, or
a non-zero exit has no answer and must run the full seam (`all.sh` does).

The seam widens to `full` when the diff cannot be pinned to what owns it: the
runner (`tests/all.sh`) or this file changed, a file at the repo root, a file
type this finder does not know, or a non-Markdown file in a directory with no
suites.

**Edges are between files, not directories.** An edge `F -> T` means tracked
source file `F` (`.py`, `.sh`, `.rs`, `.js`, `.mjs`, `.cjs`, `.ts`, `.tsx`) has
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
it is. A file in the closure that no suite is seen to reach stands for a suite
this finder cannot link to it, so it keeps every suite of its directory. The
closure does not pass *through* a suite reached only as part of a whole directory
(`"..", "X"`): what reads that directory sees the suite's text, which another
file's change leaves alone, and the suite itself is in the closure. The rules
over-match by design: an extra edge only widens the run, a missing one is the
miss this exists to close.
"""

import ast
import io
import posixpath
import re
import subprocess
import sys
import tokenize
import tomllib
from collections import Counter
from pathlib import Path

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
    r"sys\.path|pardir|\.\.|\bparent\b|__file__|include_str|importlib|\bsource\b|^\s*\.\s|ROOT|root\b"
)
SCANNED = (".py", ".sh", ".rs", ".js", ".mjs", ".cjs", ".ts", ".tsx")
# Types this finder knows: the scanned sources, prose and data. Anything else
# (an image, a binary, a file with no extension) cannot be placed, so it runs
# the full seam.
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
RUNNER = ("tests/all.sh", "tests/suite-edges.py")
CREATES = re.compile(
    r"\bmkdir|makedirs|mktemp"
)  # a line that makes the directory it names is building a fixture
SHELL_IMPORT = re.compile(r"^\s*(?:import|from)\s+(\w+)", re.M)
FROM_PACKAGE = re.compile(r"^\s*from\s+(\w+)\s+import\s+(.+)", re.M)
COMMIT_LINE = re.compile(
    r"\bcommit\b.*\s[\"']?-\w*m\b"
)  # a `git commit -m` line: its message is prose
WORD = re.compile(r"[\w.\-]+\.[A-Za-z]\w*")  # a file name as it is written in source
TAIL = re.compile(r"[^\s\"'`),;:(<>|&]*")
VARIABLE = re.compile(r"[$*{%?]")


class ScanError(Exception):
    """A tracked file could not be read: the scan has no answer."""


def tracked():
    out = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, check=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


# ---- source with comments, docstrings and commit messages removed ----------


def _strip_line_comment(line, markers):
    """Cut a `#` or `//` comment that is not inside a quoted string."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif any(line.startswith(m, i) for m in markers):
            before = line[i - 1] if i else " "
            if line.startswith("//", i) and before == ":":  # a URL scheme
                i += 1
                continue
            if line.startswith("#", i) and not before.isspace():
                i += 1
                continue
            return line[:i]
        i += 1
    return line


def _python_lines(text):
    lines = text.splitlines()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                row, col = tok.start
                lines[row - 1] = lines[row - 1][:col]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # a file that will not tokenise keeps its comments: more edges, never fewer
    try:
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                for n in range(node.lineno - 1, node.end_lineno):
                    lines[n] = ""
    except SyntaxError:
        pass
    return lines


def _c_like_lines(text):
    out, in_block = [], False
    for raw in text.splitlines():
        line = raw
        if in_block:
            if "*/" not in line:
                out.append("")
                continue
            line = line.split("*/", 1)[1]
            in_block = False
        if "/*" in line and "*/" not in line.split("/*", 1)[1]:
            line, in_block = line.split("/*", 1)[0], True
        out.append(_strip_line_comment(line, ("//",)))
    return out


def source_lines(path, text):
    """The lines of `text` that are code: a comment, a docstring and a line that
    commits with `-m` are blanked, keeping every line number."""
    if path.endswith(".py"):
        lines = _python_lines(text)
    elif path.endswith(".sh"):
        lines = [_strip_line_comment(l, ("#",)) for l in text.splitlines()]
    else:
        lines = _c_like_lines(text)
    return ["" if COMMIT_LINE.search(l) else l for l in lines]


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


def imported_modules(text):
    names = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            names.add(n.module.split(".")[0])
        elif (
            isinstance(n, ast.Call)
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
        ):
            f = n.func
            if (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")) in (
                "import_module",
                "__import__",
            ):
                names.add(n.args[0].value.split(".")[0])
    return names


def is_test_file(path):
    name = path.rsplit("/", 1)[-1]
    return name == "conftest.py" or name.endswith("_test.py")


def pytest_pythonpath():
    """The folders pytest puts on `sys.path` for every test, `/`-terminated
    (the repo root is ``). No `pyproject.toml` is none; one that does not
    read is no answer. `implement-spec/repo_scan.py` has its own copy: this
    file is copied alone into the runner suites' scratch repos, so it imports
    nothing of the repo's."""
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
        if not path.endswith(SCANNED):
            continue
        home = path.split("/", 1)[0] if "/" in path else ""
        try:
            with Path(path).open(encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as exc:
            raise ScanError(f"cannot read {path}: {exc}") from exc
        lines = source_lines(path, text)
        # A shell file imports from Python written inside it.
        imports = (
            imported_modules(text)
            if path.endswith(".py")
            else set(SHELL_IMPORT.findall(text))
            if path.endswith(".sh")
            else set()
        )
        for package, names in FROM_PACKAGE.findall(text):
            for name in re.findall(r"\w+", names):
                if f"{package}/{name}.py" in known_set:
                    add(
                        path,
                        f"{package}/{name}.py",
                        f"{path}: from {package} import {name}",
                    )
        if imports:
            here = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
            bases = [here, *(on_pytest_path if is_test_file(path) else ())]
            for mod in imports:
                near = [
                    cand
                    for base in bases
                    for cand in (f"{base}{mod}.py", f"{base}{mod}/__init__.py")
                    if cand in known_set
                ]
                # Another file's `sys.path` line may be what finds it, so a module
                # that is not beside its importer is every tracked one of the name.
                packages = (
                    f
                    for f in by_name.get("__init__.py", ())
                    if f.endswith(f"/{mod}/__init__.py")
                )
                for cand in near or (*by_name.get(f"{mod}.py", ()), *packages):
                    add(path, cand, f"{path}: import {mod}")
        if is_test_file(path):
            for folder in Path(path).parents:
                conftest = (folder / "conftest.py").as_posix()
                if conftest in known_set:
                    add(path, conftest, f"{path}: pytest loads {conftest}")
        here = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        if here:
            # A file named in source is read or run by it: any of that name under
            # the same top-level directory, wherever a variable puts the folder.
            words = set(WORD.findall("\n".join(lines)))
            for word in words:
                for cand in by_name.get(word, ()):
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
                    named = {f"{top}/{tail}"}
                    if imports and "sys.path" in span:
                        # A directory put on sys.path is reached through what the
                        # file imports from it, not through every file in it.
                        mods = [
                            f
                            for f in targets
                            if f.endswith(".py") and f.rsplit("/", 1)[1][:-3] in imports
                        ]
                        mods += [
                            f
                            for f in targets
                            if f.endswith("/__init__.py")
                            and f.split("/")[-2] in imports
                        ]
                        targets = mods or targets
                        named.update(mods)
                    for t in targets:
                        why = f"{path}:{i + 1}: {line.strip()[:100]}"
                        add(path, t, why, named=t in named)
    return edges, unnamed


# ---- selection --------------------------------------------------------------


def closure(changed, back, unnamed, suites):
    """The changed files plus every file that transitively reaches one, not
    passing through a suite reached only as part of a directory. `back` is the
    edges reversed."""
    kept = set(changed)
    work = list(kept)
    while work:
        f = work.pop()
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
    """`(verdict, words, notes)` for the changed `paths`; a word is a directory
    or a suite's label."""
    suite_dirs = {s.split("/", 1)[0] for s in suites if "/" in s}
    notes, direct, prose_only = [], set(), True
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
        if "/" not in p:
            return (
                "full",
                [],
                [f"{p} is at the repo root, which no directory of suites owns"],
            )
        if not p.endswith(KNOWN):
            return "full", [], [f"{p} is a file type the selector does not know"]
        if top not in suite_dirs:
            if not p.endswith(".md"):
                return "full", [], [f"{top}/ holds no suite ({p})"]
        else:
            prose_only = False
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
        if top in suite_dirs - direct and not suites_in(
            closure([f], back, unnamed, suites), suites
        ):
            beyond.update(s for s in suites if s.startswith(f"{top}/"))
    if prose_only:
        return "prose", sorted(beyond), notes
    # A `dirs` run keeps every suite under tests/ anyway.
    beyond = {s for s in beyond if s.split("/", 1)[0] not in direct | {"tests"}}
    if beyond:
        per_dir = Counter(s.split("/", 1)[0] for s in beyond)
        notes.append(
            f"cross-directory edges widen {' '.join(sorted(direct)) or 'nothing'} to: "
            + ", ".join(f"{d} ({n})" for d, n in sorted(per_dir.items()))
        )
    return "dirs", sorted(direct | beyond), notes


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
        if argv[:1] == ["--select"] and len(argv) == 3 and argv[1] == "--suites":
            paths, files = read_paths(sys.stdin.read()), tracked()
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
