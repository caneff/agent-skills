#!/usr/bin/env python3
"""The include closure of a change, and the clumps it implies.

A **clump** — one worker, one workspace, one PR — is one candidate: each
candidate is its own clump, in every mode. What the closure is for is
`loop.py dispatch`'s overlap, which names a clump that shares a file with a
live workspace (held only when a ruling asks, #2357). Read from each
candidate's *declared seams* — prose typed by whoever filed the ticket — that file set lies. On one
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

import collections
import json
import os
import posixpath
import re
import sys
from pathlib import Path

# The fence rule is the frontier reader's, bug-for-bug: a declaration inside
# ``` or ~~~ is quoted material, and a fence closes CommonMark's way. Both
# `declaration_section` here and `repo_scan.scanned_lines` read `visible()`
# rather than the bare `unfenced()`: an indented quotation is quoted material
# too — CommonMark's own <=3-space fence bound means 4+ spaces or a tab is a
# code block, not a fence — and neither reader has a filter of its own to drop
# it. Imported rather than copied — a second parser is a second place for the
# quoted-template bug.
from frontier import key_line, section

# `SCAN_LIMIT` and `imported_modules` are not used here: callers and tests read
# them through this module, with the other three.
from repo_scan import (
    SCAN_LIMIT,  # noqa: F401
    ClosureError,
    imported_modules,  # noqa: F401
    include_edges,
    repo_files,
)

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
        with (Path(root) / "AGENTS.md").open() as fh:
            return parse_declaration(fh.read())
    except OSError:
        return None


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

    Two candidates that share a file are two clumps: `loop.py dispatch` reports
    the overlap while the other's workspace is live, and that reads the
    `closure` each clump carries here. In `subtree` mode no closure is
    resolved and a clump carries only its files.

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
