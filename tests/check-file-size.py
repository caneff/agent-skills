#!/usr/bin/env python3
"""The file-size cap (#2430), the repo's ratcheted rule
(`docs/agents/ratchet.md`): no tracked code or Markdown file over 20 KB,
and a file already over it may not grow.

    check-file-size.py [--changed <base>]
    check-file-size.py --recipe <path>    print how to split that file

Run from the repo root (`tests/file-size.test.sh` does). Two checks:

- **The change.** A file over the cap that is new, or larger than it was at
  the merge base of HEAD and `<base>` (default: `origin/<default>`, from
  `origin/HEAD`), fails unless the list excuses it: which form of entry does
  is rule 1 of `docs/agents/ratchet.md`. A rename keeps its old size.
- **The tree.** A file over the cap and not listed in
  `tests/file-size-exceptions.txt` fails, and so does a listed path with no
  over-cap file behind it. An entry whose `#` has no reason after it fails by
  name.

Capped are code and Markdown: a suffix in `CAPPED`, or no suffix and a `#!`
first line.
Exempt: generated and vendored files
(`docs/agents/review-generated-paths.txt`), every file under a directory
named in `.skill-lock.json` (its `skills` keys) or `.extra-skills.json` (its
keys), the skills copied in from other people's repos (`OURS` excepted: the
lock still names `implement`, but that code is this repo's own now, and
`skills-safe-update` reads the lock, so it keeps the key), anything under a
`fixtures` or `*_golden` directory, `docs/research/` notes (its code is not
exempt) and the append-only logs in `LOGS`.

- **The split.** A change that takes an over-cap file under it, or drops its
  entry, and adds files under its directory is judged by
  `tests/check_split.py`: no other file may still import a moved name from
  the old file, and no piece may import another's underscore name. A split
  in a language it does not read prints "not judged".

Exit 0 when it ran and found nothing, 1 otherwise, a base, a list or a lock
file it could not read or parse included: a check that did not run is never
a pass."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(HERE))
import check_split
import shellcmd
from ratchet_ticket import LIST, entries
from tracked_scan import is_suite_code

PREFIX = "check-file-size"
CAP = 20 * 1024
GENERATED = "docs/agents/review-generated-paths.txt"
LOGS = ("docs/agents/friction-log.md",)
SKILL_LOCK = ".skill-lock.json"
# Named by a lock file, written here since: capped like any other directory.
OURS = frozenset({"implement"})
EXTRA_LOCK = ".extra-skills.json"
NOTES = "docs/research/"
CAPPED = frozenset(
    {
        ".md",
        ".py",
        ".sh",
        ".bash",
        ".bats",
        ".rs",
        ".js",
        ".mjs",
        ".cjs",
        ".jsx",
        ".ts",
        ".tsx",
        ".ps1",
        ".vbs",
        ".css",
        ".html",
    }
)

KEEP_WHOLE = (
    "; or keep it whole: give its line in tests/file-size-exceptions.txt a "
    "`# reason` naming the seam you tried and the names that would have crossed it"
)
SOUND = (
    "cut only where something varies on its own: a second adapter, a retired "
    "pass, a separate `AGENTS.md` key with its own callers, a language path, a "
    "mode entered by a literal command, a behaviour under test"
)
SKILL_RECIPE = (
    "move the sections only one branch reads into `references/` files loaded on "
    "demand, as `implement-spec/references/` does; a reference needs a "
    "condition that is not true on every run, or it is the same text in two "
    "files; " + SOUND
)
SOURCE_RECIPE = (
    "split it into deep modules along existing responsibilities (a binary keeps "
    "a thin `main`), its tests with it; " + SOUND + "; the names other files "
    "import from a piece should be few against what it hides"
)
TEST_RECIPE = (
    "split by behaviour, following the split of the source it tests; shared "
    "names go in a helper module, never imported from another test file"
)
MARKDOWN_RECIPE = (
    "move a section read only sometimes into a linked file of its own, one "
    "whose reader arrives by a condition that is not true on every read"
)
OTHER_RECIPE = (
    "move one responsibility into a sourced file or a script of its own, "
    "entered by a mode or command of its own"
)
SOURCE = (".py", ".rs", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True
    ).stdout.decode("utf-8", "surrogateescape")


def recipe(path):
    p = Path(path)
    if p.name == "SKILL.md":
        return SKILL_RECIPE
    # A `tests` directory also holds the runner and its tooling; only Rust's
    # integration tests are tests by where they sit.
    if (
        p.stem.endswith(("_test", ".test"))
        or (p.suffix == ".rs" and "tests" in p.parts)
        or (p.suffix == ".py" and p.is_file() and is_suite_code(".", path))
    ):
        return TEST_RECIPE
    if p.suffix == ".md":
        return MARKDOWN_RECIPE
    if p.suffix in SOURCE:
        return SOURCE_RECIPE
    return OTHER_RECIPE


def is_capped_kind(path):
    suffix = Path(path).suffix
    if suffix:
        return suffix in CAPPED
    with Path(path).open("rb") as f:
        return f.read(2) == b"#!"


def vendored_dirs():
    """The directories copied in from other repos, named by the two lock files.
    A lock file that is missing or unparseable raises, so the check fails
    instead of reading it as "nothing is vendored"."""
    names = set()
    for lock, key in ((SKILL_LOCK, "skills"), (EXTRA_LOCK, None)):
        try:
            data = json.loads(Path(lock).read_text())
            if key:
                data = data[key]
            if not isinstance(data, dict):
                raise TypeError("not an object")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise shellcmd.CmdError(
                f"{lock} cannot be read as a lock file: {exc}"
            ) from exc
        names.update(data)
    return names - OURS


def is_exempt(path, vendored):
    dirs = path.split("/")[:-1]
    return (
        (dirs and dirs[0] in vendored)
        or path in LOGS
        or (path.startswith(NOTES) and path.endswith(".md"))
        or any(d == "fixtures" or d.endswith("_golden") for d in dirs)
    )


def generated_excludes():
    try:
        text = Path(GENERATED).read_text()
    except FileNotFoundError:
        return []
    lines = (line.strip() for line in text.splitlines())
    return [f":(exclude){x}" for x in lines if x and not x.startswith("#")]


def over_cap():
    """`{path: bytes}` of the tracked files the cap applies to that exceed it."""
    listed = git("ls-files", "-z", "--", ".", *generated_excludes()).split("\0")
    found = {}
    vendored = vendored_dirs()
    for path in filter(None, listed):
        file = Path(path)
        if is_exempt(path, vendored) or file.is_symlink() or not file.is_file():
            continue
        size = file.stat().st_size
        if size > CAP and is_capped_kind(path):
            found[path] = size
    return found


def base_sizes(base):
    """`(sizes, renames)`: each path's bytes at the merge base of HEAD and
    `base`, and `{new path: old path}` for what the change renamed."""
    fork = git("merge-base", base, "HEAD").strip()
    sizes = {}
    for entry in filter(None, git("ls-tree", "-r", "-l", "-z", fork).split("\0")):
        meta, path = entry.split("\t", 1)
        size = meta.split()[-1]
        if size != "-":
            sizes[path] = int(size)
    fields = iter(git("diff", "--name-status", "-M", "-z", fork).split("\0"))
    renames = {}
    for status in filter(None, fields):
        old = next(fields)
        if status.startswith(("R", "C")):
            new = next(fields)
            if status.startswith("R"):
                renames[new] = old
    return sizes, renames


def problems(base):
    exceptions = entries(Path(LIST).read_text())
    big = over_cap()
    sizes, renames = base_sizes(base)
    for path, size in sorted(big.items()):
        before = sizes.get(renames.get(path, path))
        crossed = before is not None and before <= CAP
        excused = path in exceptions and (
            exceptions[path] is None if crossed else bool(exceptions[path])
        )
        if excused:
            continue
        if before is None:
            why = f"{size} bytes, a new file over the {CAP}-byte cap"
        elif size > before:
            why = f"grew from {before} to {size} bytes, past the {CAP}-byte cap"
        elif path not in exceptions:
            why = f"{size} bytes, over the {CAP}-byte cap and not listed in {LIST}"
        else:
            continue
        if crossed:
            refused = (
                "its `# reason` entry does not excuse a change that crosses the cap. "
                if exceptions.get(path)
                else ""
            )
            way_out = (
                f"{refused}"
                f"List it as owed in this change: add the bare path `{path}` to "
                f"{LIST} (no `# reason`; keeping it whole is the ratchet ticket's "
                f"call), or split it now along a sound seam: {recipe(path)}."
            )
        else:
            way_out = f"To split it: {recipe(path)}{KEEP_WHOLE}."
        yield f"{path}: {why}\n  {way_out}"
    for path, reason in exceptions.items():
        if reason == "":
            yield f"{path}: listed in {LIST} with an empty reason; write one or drop the #"
        if path not in big:
            yield (
                f"{path}: listed in {LIST} but no capped file over {CAP} bytes "
                "is there; remove the entry"
            )


def split_report(base):
    """`(refusals, notes)` of the split check against the merge base."""
    return check_split.split_report(git("merge-base", base, "HEAD").strip(), CAP)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--changed", metavar="BASE")
    ap.add_argument("--recipe", metavar="PATH")
    args = ap.parse_args()
    if args.recipe:
        print(f"To split {args.recipe}: {recipe(args.recipe)}{KEEP_WHOLE}.")
        return 0
    try:
        base = args.changed or shellcmd.default_branch(".")
        found = list(problems(base))
        refusals, notes = split_report(base)
        found += refusals
    except (OSError, subprocess.CalledProcessError, shellcmd.CmdError) as exc:
        why = getattr(exc, "stderr", None) or exc
        if isinstance(why, bytes):
            why = why.decode(errors="replace").strip()
        print(f"{PREFIX}: cannot judge the file sizes: {why}", file=sys.stderr)
        return 1
    for line in notes:
        print(line)
    for line in found:
        print(line, file=sys.stderr)
    if found:
        return 1
    print(f"{PREFIX}: no capped file grew or is unlisted over {CAP} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
