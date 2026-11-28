#!/usr/bin/env python3
"""The include closure of a change, and the clumps it implies.

A **clump** — one worker, one workspace, one PR — is one candidate: each
candidate is its own clump, in every mode. What the closure is for is
`loop.py dispatch`'s hold, which keeps a clump off the frontier while a live
workspace shares a file with it. Read from each candidate's *declared seams*
— prose typed by whoever filed the ticket — that file set lies. On one
earlier spec run a ticket named each component's `update` and `validate` and
nothing about skyscraper; its diff touched 41 files across six example
families through a shared `#include ../_shared/line-kind.js`, and collided
with a worker already committing to four of them.

So the file set is the **include closure** instead: the files a change
to a candidate's target files actually regenerates. The repo declares its
include directive and its generator command in `AGENTS.md` and this resolver
follows that declaration one hop. It never runs the generator — resolving the
closure empirically would cost one regeneration per candidate per wave.

The files scanned are the ones `git ls-files` lists — tracked, plus untracked
and not ignored — so the repo must be a git repository.

The grammar, the two modes and what each answers: `references/closure.md`.
"""

import ast
import collections
import json
import os
import posixpath
import re
import subprocess
import sys
import warnings

# The fence rule is the frontier reader's, bug-for-bug: a declaration inside
# ``` or ~~~ is quoted material, and a fence closes CommonMark's way. Both
# `declaration_section` and `scanned_lines` read `visible()` rather than the
# bare `unfenced()`: an indented quotation is quoted material too —
# CommonMark's own <=3-space fence bound means 4+ spaces or a tab is a code
# block, not a fence — and neither reader has a filter of its own to drop it.
# Imported rather than copied — a second parser is a second place for the
# quoted-template bug.
from frontier import key_line, section, visible

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common")
)
from shellcmd import scrubbed_env

_CLOSURE_HEADING = re.compile(
    r"^ {0,3}#{1,6}[ \t]+include closure[ \t]*:?[ \t]*$", re.IGNORECASE
)
# `- **Directive**: `#include <path>`` — the key line grammar is
# `frontier.key_line`, shared with `implement-spec/closing_ticket.py`.
# "None", however it is dressed, as a *statement*: `None`, `- None`,
# `None — nothing here is generated.` What follows it must end the clause, so
# that `None of the docs are generated, but examples/ are` — a sentence
# somebody will write in this section one day — is read as prose this grammar
# cannot parse rather than as "this repo has no include graph", which would
# clump every candidate alone and dispatch two workers into the same files.
# Silence is a third answer again; see `declaration`.
_NONE = re.compile(r"^[-*\s]*none[ \t]*([.,;:\u2014\u2013-]|$)", re.IGNORECASE)


PATH_SLOT = "<path>"
# The one directive that is not a template: a Python import names a module,
# not a path, so the form is read by `python_edges` instead of matched by
# `directive_pattern`.
PYTHON_IMPORTS = "python imports"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".claude"}
MARKDOWN = {"md", "markdown"}
# A whole file is scanned, however long. This is only the ceiling on what one
# file may cost in memory before the resolver refuses to answer at all: past
# it the closure is unresolved and says so, never a partial scan reported as a
# complete one. 32 MB clears every text file a repo plausibly tracks — this
# repo's largest, a 3.5 MB minified bundle, is scanned whole.
SCAN_LIMIT = 32_000_000


class ClosureError(Exception):
    """The closure could not be resolved from a declaration. The caller
    decides whether that is fatal or a fall back to conservative clumping."""


# What a repo's `AGENTS.md` says regenerates what. `directive` is a template
# naming where a path sits in the repo's include line — `#include <path>` — or
# `None` when the repo states it has no include graph at all. `generator` is
# the command that regenerates, reported and never run.
Declaration = collections.namedtuple("Declaration", "directive generator relative_to")
Declaration.__new__.__defaults__ = (None, None, "file")


def declaration_section(text):
    """The lines under an `## Include closure` heading, or `None` when the
    document has no such section — silence, which is not a declaration."""
    return section(text, _CLOSURE_HEADING)


def parse_declaration(text):
    """`Declaration` for a repo's `AGENTS.md` text, or `None` when it
    declares nothing."""
    section = declaration_section(text)
    if section is None:
        return None
    fields = {}
    for line in section.splitlines():
        pair = key_line(line)
        if pair:
            key, value = pair
            fields[key] = value.strip("`")
    directive = fields.get("directive")
    if not directive:
        # A stated `None` is an answer: this repo generates nothing, so a
        # closure is the candidate's own files. Anything else in the section
        # states nothing this grammar can read, which is silence.
        if _NONE.match(section):
            return Declaration()
        return None
    return Declaration(
        directive=directive,
        generator=fields.get("generator"),
        relative_to=fields.get("paths") or "file",
    )


def declaration(root):
    """`Declaration` for a repo on disk, or `None` when its `AGENTS.md` is
    missing or declares nothing."""
    try:
        with open(f"{root}/AGENTS.md") as fh:
            return parse_declaration(fh.read())
    except OSError:
        return None


def is_python_imports(directive):
    """Whether the declared directive is the Python-imports form, whatever its
    case or spacing."""
    return " ".join((directive or "").lower().split()) == PYTHON_IMPORTS


def imported_modules(rel, text):
    """The absolute module names a Python file imports, as dotted strings,
    plus `module.name` for each `from module import name` so a submodule
    import resolves to its own file. Relative imports are out of scope.

    Parsed rather than matched: an import inside a string or comment is not
    one. A file that does not parse raises, because "cannot tell" read as
    "imports nothing" is a missing edge."""
    try:
        with warnings.catch_warnings():
            # A valid file's escape-sequence warning is not an import answer,
            # and must not reach stderr or, under -W error, fail the run.
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ClosureError(f"cannot read imports of {rel}: {exc}") from exc
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.append(node.module)
            names.extend(f"{node.module}.{a.name}" for a in node.names)
    return names


def python_references(rel, text):
    """The paths an `.py` file's imports may name: for each module `a.b`,
    `a/b.py` and `a/b/__init__.py`."""
    out = []
    for name in imported_modules(rel, text):
        stem = name.replace(".", "/")
        out += [f"{stem}.py", f"{stem}/__init__.py"]
    return out


def _path_value(node, rel, env):
    """A `sys.path` argument's directory as a repo-relative posix string, or
    `None` when this reader cannot say. Reads the forms this repo's scripts
    use: string constants, `__file__`, names bound once at module level,
    `os.path.dirname/abspath/realpath/normpath/join`, `str`, `Path`,
    `.resolve()`, `.parent`, `.parents[n]` and the `/` operator. Anything
    else is unresolved, and an unresolved insert adds no edge."""

    def val(n):
        return _path_value(n, rel, env)

    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return rel if node.id == "__file__" else env.get(node.id)
    if isinstance(node, ast.Attribute) and ast.unparse(node) in (
        "os.pardir",
        "os.path.pardir",
    ):
        return ".."
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = val(node.left), val(node.right)
        return (
            None
            if left is None or right is None
            else posixpath.normpath(posixpath.join(left, right))
        )
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        inner = val(node.value)
        return None if inner is None else posixpath.dirname(inner)
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, int)
        and node.slice.value >= 0
    ):
        inner = val(node.value.value)
        if inner is None:
            return None
        for _ in range(node.slice.value + 1):
            inner = posixpath.dirname(inner)
        return inner
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "resolve"
        and not node.args
    ):
        return val(node.func.value)
    if isinstance(node, ast.Call) and not node.keywords:
        func = ast.unparse(node.func)
        args = [val(a) for a in node.args]
        if None in args or (not args and func != "os.path.join"):
            return None
        if (
            func
            in (
                "os.path.abspath",
                "os.path.realpath",
                "os.path.normpath",
                "str",
                "Path",
                "pathlib.Path",
            )
            and len(args) == 1
        ):
            return posixpath.normpath(args[0])
        if func == "os.path.dirname" and len(args) == 1:
            return posixpath.dirname(args[0])
        if func == "os.path.join" and args:
            return posixpath.normpath(posixpath.join(*args))
    return None


def path_bases(rel, text):
    """The repo-relative directories a Python file puts on `sys.path` with
    `sys.path.insert(i, X)` or `sys.path.append(X)`: a module the file
    imports may live in any of them (#1981). Names bound once at module level
    (`HERE = ...`) are followed. An insert this reader cannot evaluate, or
    one that points outside the repo, adds nothing. Every insert in the file
    counts, wherever it sits, as the over-matching direction is the safe one.
    A file that does not parse is `imported_modules`' refusal, not this one's."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    env = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            value = _path_value(node.value, rel, env)
            if value is not None:
                env[node.targets[0].id] = value
    bases = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and ast.unparse(node.func) in ("sys.path.insert", "sys.path.append")
        ):
            continue
        arg = None
        if node.func.attr == "insert" and len(node.args) == 2:
            arg = node.args[1]
        elif node.func.attr == "append" and len(node.args) == 1:
            arg = node.args[0]
        base = None if arg is None else _path_value(arg, rel, env)
        if base is not None:
            base = posixpath.normpath(base)
            if base != ".." and not base.startswith("../") and not base.startswith("/"):
                bases.append("" if base == "." else base)
    return list(dict.fromkeys(bases))


def directive_pattern(directive):
    """The repo's include line as a regex with the path captured. The
    declaration is a template — `#include <path>`, `{% include "<path>" %}` —
    so everything but `<path>` is matched literally and the repo is never
    asked to write a regex into a doc for agents."""
    if PATH_SLOT not in directive:
        raise ClosureError(
            f"the declared directive `{directive}` has no `{PATH_SLOT}` in it"
        )
    head, _, tail = directive.partition(PATH_SLOT)
    # A path runs to the next literal the template names, or to whitespace
    # when the template ends at the path.
    slot = r"(.+?)" if tail.strip() else r"(\S+)"
    return re.compile(re.escape(head) + slot + re.escape(tail))


def canonical(root, path):
    """One repo-relative posix spelling for a candidate's file, whatever the
    ticket or the command line wrote: `./a/x.js`, `a//x.js` and an absolute
    path inside `root` all come back `a/x.js`.

    Both modes compare paths, and two spellings of one file collide with
    nobody — the silent under-clumping this whole reader exists to stop. A
    path that leaves the repo is refused rather than guessed at."""
    text = str(path).replace(os.sep, "/").strip()
    if posixpath.isabs(text) or (len(text) > 1 and text[1] == ":"):
        absolute = os.path.realpath(text)
        inside = os.path.realpath(root)
        rel = os.path.relpath(absolute, inside).replace(os.sep, "/")
    else:
        rel = posixpath.normpath(text)
    if rel == ".." or rel.startswith("../"):
        raise ClosureError(f"candidate file outside the repo: {path}")
    return rel


def git_listing(root):
    """The paths git lists under `root`: tracked, plus untracked and not
    ignored, minus `SKIP_DIRS`. A non-zero exit, or git skipping an unreadable
    directory, raises `ClosureError`."""
    # A caller's Git environment must not redirect this scan to its repo:
    # `shellcmd`'s scrub, the one every caller shares. GIT_CONFIG_* survives
    # it, and a `safe.directory` passed that way is what lets the scan read a
    # checkout owned by another user. Not `shellcmd.git` itself: the listing
    # is bytes (a path need not be UTF-8) and LC_ALL=C pins the warning text
    # matched below, and that call offers neither.
    env = {**scrubbed_env(), "LC_ALL": "C"}
    # The --exclude arguments are not redundant with the walk's SKIP_DIRS
    # filter: for --others they keep git from opening an unreadable
    # node_modules/, which it warns about and the check below refuses.
    try:
        listed = subprocess.run(
            [
                "git",
                "-C",
                root,
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
                *(f"--exclude={d}/" for d in sorted(SKIP_DIRS)),
            ],
            capture_output=True,
            env=env,
        )
    except OSError as exc:
        raise ClosureError(f"cannot read {root}: {exc}") from exc
    # Exit status decides; stderr is only the message. Git writes to stderr on
    # good runs too (a config warning). The one warning that is a failure
    # is an unreadable directory: git skips it and exits zero, and its files
    # would silently drop out of the closure.
    if listed.returncode or b"could not open directory" in listed.stderr:
        raise ClosureError(
            f"cannot read {root}: git ls-files: {os.fsdecode(listed.stderr).strip()}"
        )
    return {os.fsdecode(p) for p in listed.stdout.split(b"\0") if p}


def repo_files(root):
    """Tracked and untracked non-ignored files under `root`, minus
    `SKIP_DIRS`, as repo-relative posix paths. Text is not filtered here —
    `read_text` drops what does not read as text, since that needs the bytes.

    A directory that cannot be read raises rather than vanishing: a dropped
    directory is a dropped includer, and a closure short of one file clumps
    two workers apart that belong together."""

    def refuse(error):
        raise ClosureError(f"cannot read {getattr(error, 'filename', root)}: {error}")

    files = git_listing(root)
    # The walk descends only into directories git listed a file under, so an
    # unreadable gitignored directory never fails the resolve.
    directories = set()
    for path in files:
        parent = posixpath.dirname(path)
        while parent:
            directories.add(parent)
            parent = posixpath.dirname(parent)

    out = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=refuse):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in SKIP_DIRS
            and os.path.relpath(os.path.join(dirpath, d), root).replace(os.sep, "/")
            in directories
        )
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel in files:
                out.append(rel)
    return out


def read_text(path, limit=SCAN_LIMIT):
    """A file's whole text, or `None` when it holds no text to read.

    `None` means one thing only — this file is not text, so it declares no
    includes. A file that could not be *opened* is not that: it is "I cannot
    tell", and it raises. The module refuses to guess about a directory it
    cannot list (`repo_files`), and guessing about a file it cannot open would
    be the same answer with the opposite posture.

    Nothing is truncated. A directive past a cutoff read as absent is a
    missing edge, and a missing edge is two workers in the same files — the
    cost an earlier spec run paid. A file past `limit` therefore fails the
    resolve rather than being read in part and reported whole."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(limit + 1)
    except OSError as exc:
        raise ClosureError(f"cannot read {path}: {exc}") from exc
    if len(raw) > limit:
        raise ClosureError(
            f"{path} is larger than the {limit}-byte scan limit; "
            "a partial scan would report a closure it did not resolve"
        )
    if b"\0" in raw:
        return None
    return raw.decode("utf-8", errors="ignore")


def scanned_lines(rel, text):
    """The lines of one file a directive may be read from.

    In Markdown a fenced block, or an indented one (CommonMark's own
    <=3-space fence bound means 4+ spaces or a tab is a code block, not a
    fence), is quotation by definition, so a doc that *shows* the repo's
    include line — `references/closure.md` does, and so will any doc
    explaining the grammar, fenced or indented — must not register as an
    edge. Everywhere else every line counts: a ``` line in source code means
    nothing in particular, and treating it as a fence would hide the real
    directives after it, which is the under-clumping direction."""
    lines = text.splitlines()
    if rel.rsplit(".", 1)[-1].lower() in MARKDOWN:
        return [line for _, line in visible(lines)]
    return lines


def include_edges(root, decl, limit=SCAN_LIMIT):
    """`{included path: {files that include it}}` over the whole repo — one
    scan, whatever the queue's size. Resolving this per candidate is the
    expense the declaration exists to avoid.

    Every failure here is fatal by design: a closure resolved from a scan that
    partly failed is a precise-looking answer with a hole in it, and the hole
    is where two workers meet."""
    python = is_python_imports(decl.directive)
    pattern = None if python else directive_pattern(decl.directive)
    files = repo_files(root)
    tracked = set(files)
    edges = {}
    for rel in files:
        if python and not rel.endswith(".py"):
            continue
        text = read_text(os.path.join(root, rel), limit)
        if text is None:
            if python:
                # A `.py` that does not read as text has imports nobody can
                # list; "cannot tell" is not "imports nothing".
                raise ClosureError(f"cannot read imports of {rel}: not text")
            continue
        if python:
            try:
                references = python_references(rel, text)
            except ClosureError:
                # A fixture may be broken on purpose (#1981); every other
                # file that does not parse fails the resolve by name.
                if "fixtures" in rel.split("/")[:-1]:
                    continue
                raise
            inserted = path_bases(rel, text)
        else:
            references = [
                m.group(1).strip()
                for line in scanned_lines(rel, text)
                for m in pattern.finditer(line)
            ]
        for reference in references:
            targets = [resolve_reference(rel, reference, decl.relative_to)]
            if python:
                # Also the directories this file puts on `sys.path` (#1981).
                targets += [
                    posixpath.normpath(posixpath.join(b, reference)) for b in inserted
                ]
            for target in targets:
                # A Python name with no tracked file is stdlib or third-party.
                if python and target not in tracked:
                    continue
                edges.setdefault(target, set()).add(rel)
    return edges


def resolve_reference(includer, reference, relative_to):
    """The repo-relative path an include line names, from the file that
    wrote it. Declared `paths: repo-root` reads the reference as written;
    the default reads it against the including file's own directory, which
    is what `#include ../_shared/line-kind.js` means."""
    reference = reference.strip().strip("\"'")
    base = "" if "root" in relative_to else posixpath.dirname(includer)
    return posixpath.normpath(posixpath.join(base, reference))


def resolve_closure(root, files, decl=None, edges=None):
    """`(repo, files) -> file set`: the files a change to `files`
    regenerates, **one hop** — the candidate's own files plus every file
    that includes one of them.

    One hop is the declared cost ceiling, not an approximation of a
    transitive walk: the second hop is where the graph flattens into "most
    of the repo" and stops separating any two candidates. A repo whose
    generator cascades states that by declaring the hub file as a target,
    not by asking this resolver to walk further.

    Returns the files themselves when the repo declares it has no include
    graph, and raises `ClosureError` when it declares nothing at all — the
    caller falls back to the named files alone, which is a decision above this
    function.
    """
    decl = decl if decl is not None else declaration(root)
    if decl is None:
        raise ClosureError(f"{root}/AGENTS.md declares no include closure")
    targets = {canonical(root, f) for f in files}
    if not decl.directive:
        return targets
    edges = include_edges(root, decl) if edges is None else edges
    closure = set(targets)
    for target in targets:
        closure |= edges.get(target, set())
    return closure


# The three states the opening report must tell apart. A controller reading
# "conservative" needs to know whether the repo said nothing — a gap someone
# should close — or said None, which is the truth about that repo.
ANNOUNCEMENTS = {
    "closure": (
        "clumping: include closure, from AGENTS.md "
        "(directive `{directive}`, generator `{generator}`); each "
        "candidate is its own clump"
    ),
    "no-include-graph": (
        "clumping: include closure, from AGENTS.md "
        "(declared None: this repo has no include graph, so "
        "each candidate closes over its own files); each "
        "candidate is its own clump"
    ),
    "subtree": (
        "clumping: no closure \u2014 AGENTS.md declares no include "
        "closure, so the hold reads only the files each candidate "
        "names, and the files under a directory a candidate names; each "
        "candidate is its own clump"
    ),
}


def mode(decl):
    """Which of the three answers this repo gave: a declared directive, a
    stated `None`, or silence."""
    if decl is None:
        return "subtree"
    return "no-include-graph" if not decl.directive else "closure"


def announcement(decl):
    """The line the run's opening report carries, in stated words, saying
    which of the three modes this repo got. One cascade, in `mode`: a fourth
    state must not need editing in two places to be announced."""
    return ANNOUNCEMENTS[mode(decl)].format(
        directive=decl.directive if decl else None,
        generator=(decl.generator if decl else None) or "none declared",
    )


def clumps(root, candidates, decl=None):
    """`(candidates) -> clumping`: every candidate its own clump, lowest ticket
    first, with the mode and the announcement line.

    A candidate is `{"number": <n>, "files": [...]}` — the files its ticket
    targets. The answer carries the mode and the announcement line as well as
    the clumps, because a controller reading them has to know whether the
    closures were resolved precisely or not at all.

    Two candidates that share a file are two clumps: `loop.py dispatch` holds
    one off the frontier while the other's workspace is live, and that hold
    reads the `closure` each clump carries here. In `subtree` mode no closure
    is resolved and a clump carries only its files.

    The whole queue is resolved against one repo scan, not one per
    candidate: that scan is the entire reason the declaration exists.
    """
    decl = decl if decl is not None else declaration(root)
    how = mode(decl)
    named = {c["number"]: {canonical(root, f) for f in c["files"]} for c in candidates}
    closures = {}
    if how != "subtree":
        edges = include_edges(root, decl) if decl.directive else {}
        for c in candidates:
            closures[c["number"]] = resolve_closure(root, c["files"], decl, edges)

    def clump(number):
        out = {"tickets": [number], "files": sorted(named[number])}
        if how != "subtree":
            # Only where a closure was resolved. In subtree mode there is no
            # closure, and a `closure` key holding the tickets' declared files
            # would hand a consumer the declared seams this reader exists to
            # stop trusting.
            out["closure"] = sorted(closures[number])
        return out

    return {
        "mode": how,
        "announcement": announcement(decl),
        "clumps": [clump(n) for n in sorted(named)],
    }


# What counts as a tracked source file for the closure cap (#1981); the same
# kinds `tests/suite-edges.py` scans.
SOURCE_SUFFIXES = (".py", ".sh", ".rs", ".js", ".mjs", ".cjs", ".ts", ".tsx")
CLOSURE_CAP = 4  # a closure may cover at most 1/CLOSURE_CAP of the source files


def source_total(repo):
    """How many tracked source files `repo` holds, or `None` when git cannot
    list them (`closure.repo_files`'s refusal)."""
    try:
        return sum(f.endswith(SOURCE_SUFFIXES) for f in repo_files(repo))
    except ClosureError:
        return None


def cap_closures(clumps, total):
    """`(clumps, notes)`: a clump whose `closure` covers more than a quarter
    of `total` source files holds only its own `files`, and one note per such
    clump says the cap applied (#1981). A flat repo's closure can cover most
    of the tree, and holding on it ran a whole spec near-serial. A clump with
    no `files` keeps its closure and says so: there is nothing narrower to
    hold on. The clumps passed in are not mutated."""
    out, notes = [], []
    for clump in clumps:
        wide = clump.get("closure")
        # Source files against source files: the total counts only those.
        covered = (
            sum(f.endswith(SOURCE_SUFFIXES) for f in wide)
            if isinstance(wide, list)
            else 0
        )
        if covered * CLOSURE_CAP <= total:
            out.append(clump)
            continue
        label = f"#{min(clump['tickets'])}: closure of {covered} source files exceeds 1/{CLOSURE_CAP} of {total} source files"
        if not clump.get("files"):
            out.append(clump)
            notes.append(
                f"closure cap not applied to {label}, and it names no files of its own"
            )
            continue
        out.append({k: v for k, v in clump.items() if k != "closure"})
        notes.append(f"closure cap applied to {label}; held on its own files only")
    return out, notes


def render(clumping):
    lines = [clumping["announcement"]]
    for clump in clumping["clumps"]:
        tickets = ", ".join(f"#{n}" for n in clump["tickets"])
        paths = clump.get("closure")
        what = "in the closure" if paths is not None else "named, no closure resolved"
        paths = clump["files"] if paths is None else paths
        noun = "file" if len(paths) == 1 else "files"
        lines.append(f"clump {tickets}  ({len(paths)} {noun} {what})")
        lines.extend(f"    {path}" for path in paths)
    return "\n".join(lines)


def parse_candidate(spec):
    """`<n>=<path>[,<path>...]` — one candidate and the files its ticket
    targets."""
    number, sep, files = spec.partition("=")
    if not sep or not number.strip().lstrip("#").isdigit():
        raise ClosureError(f"not a candidate: {spec}")
    paths = [f.strip() for f in files.split(",") if f.strip()]
    if not paths:
        raise ClosureError(f"candidate {number} names no files")
    return {"number": int(number.strip().lstrip("#")), "files": paths}


def main(argv):
    # `--json` prints the clump list `loop.py dispatch --candidates` reads,
    # and the announcement to stderr, so a redirect to the candidates file
    # does not take the line the opening report carries with it.
    as_json = "--json" in argv[1:]
    unknown = [a for a in argv[1:] if a.startswith("--") and a != "--json"]
    if unknown:
        print(f"closure.py: unknown option {unknown[0]}", file=sys.stderr)
        return 2
    argv = [a for a in argv if a != "--json"]
    if len(argv) < 3:
        print(
            "usage: closure.py [--json] <repo-root> <n>=<path>[,<path>]...",
            file=sys.stderr,
        )
        return 2
    try:
        candidates = [parse_candidate(spec) for spec in argv[2:]]
        clumping = clumps(argv[1], candidates)
        if as_json:
            print(clumping["announcement"], file=sys.stderr)
            print(json.dumps(clumping["clumps"], indent=2))
        else:
            print(render(clumping))
    except ClosureError as exc:
        print(f"closure.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
