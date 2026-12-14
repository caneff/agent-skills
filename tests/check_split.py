"""The split check of the file-size gate (#2779): when a change takes a file
from over the cap on the base to under it (or deletes it, or removes its list
entry) and adds files under the old file's directory, at any depth, those
files are the split's pieces, and two mistakes that can be counted are
refused:

1. a caller left on the old path: a name now defined in a piece is still
   imported from the old file by another file (a test file counts);
2. a private name crossing pieces: one file of the split imports an
   underscore-prefixed name from another.

Languages read: Python only (`import`/`from ... import` and `module.name`
attribute use, by the module's file stem and dotted path). A Python split's
pieces are the added `.py` files; a split of a file in another language is
reported as not judged, with its suffix, and does not fail. A file that cannot
be parsed is named in the note, never skipped in silence. Any other change is
not judged and prints nothing."""

import ast
import subprocess
from pathlib import Path

from ratchet_ticket import LIST, entries


def _git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True
    ).stdout.decode("utf-8", "surrogateescape")


def _changes(fork):
    """`(added, gone, modified, renamed)`: paths added, deleted or renamed away,
    modified, and `{new: old}` renames, between `fork` and the working tree."""
    fields = iter(_git("diff", "--name-status", "-M", "-z", fork).split("\0"))
    added, gone, modified, renamed = [], [], [], {}
    for status in filter(None, fields):
        first = next(fields)
        if status.startswith(("R", "C")):
            new = next(fields)
            if status.startswith("R"):
                gone.append(first)
                renamed[new] = first
            else:
                added.append(new)
        elif status == "A":
            added.append(first)
        elif status == "D":
            gone.append(first)
        elif status == "M":
            modified.append(first)
    return added, gone, modified, renamed


def _size_at(fork, path):
    try:
        return int(_git("cat-file", "-s", f"{fork}:{path}"))
    except subprocess.CalledProcessError:
        return None


def _defined(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return names


def _module_is(importer, level, parts, target):
    stem = Path(target).stem
    if level:
        base = Path(importer).parent
        for _ in range(level - 1):
            base = base.parent
        module = base.joinpath(*[p for p in parts if p])
        # `from . import x` at the root names no module file (`.`).
        return module.name != "" and module.with_suffix(".py").as_posix() == target
    dotted = Path(target).with_suffix("").parts
    return parts[-1] == stem and tuple(parts) == dotted[len(dotted) - len(parts) :]


def _imports(path, tree, target):
    """`(names, aliases)`: names `path` imports from `target`, and the local
    names bound to `target` itself."""
    names, aliases = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if _module_is(path, node.level, (node.module or "").split("."), target):
                names += [a.name for a in node.names]
            else:
                # `from pkg import module`: the imported name is the module.
                for a in node.names:
                    parts = [*(node.module or "").split("."), a.name]
                    if _module_is(path, node.level, [p for p in parts if p], target):
                        aliases.add(a.asname or a.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                if _module_is(path, 0, a.name.split("."), target):
                    aliases.add(a.asname or a.name.split(".")[-1])
    return names, aliases


def _names_from(path, tree, target):
    """The names `path` takes from `target`: imported by name, or read as
    `module.name` through a local name bound to `target`."""
    names, aliases = _imports(path, tree, target)
    used = [
        n.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id in aliases
    ]
    return dict.fromkeys(names + used)


def _parse(path, text=None):
    return ast.parse(Path(path).read_text() if text is None else text)


def _listed_at(fork):
    """The exception list's paths at `fork` and now; a list absent at either
    reads as empty there."""
    try:
        before = entries(_git("show", f"{fork}:{LIST}"))
    except subprocess.CalledProcessError:
        before = {}
    now = entries(Path(LIST).read_text()) if Path(LIST).is_file() else {}
    return before, now


def _within(piece, old):
    """Whether `piece` sits under `old`'s directory, at any depth."""
    return Path(old).parent in Path(piece).parents


def split_report(fork, cap):
    """`(refusals, notes)` for the change from `fork` to the working tree."""
    added, gone, modified, renamed = _changes(fork)
    listed_before, listed_now = _listed_at(fork)
    shrunk = []
    for old in dict.fromkeys([*gone, *modified]):
        before = _size_at(fork, old)
        file = Path(old)
        under = not file.exists() or file.stat().st_size <= cap
        unlisted = old in listed_before and old not in listed_now
        if before and before > cap and (under or unlisted):
            shrunk.append(old)
    refusals, notes = [], []
    for old in shrunk:
        pieces = [
            p
            for p in added + [n for n, o in renamed.items() if o == old]
            if _within(p, old) and Path(p).is_file() and p != old
        ]
        if not pieces:
            continue
        suffix = Path(old).suffix
        if suffix != ".py":
            notes.append(
                f"check-file-size: the split of {old} was not judged: only "
                f"Python splits are read, and {old} is {suffix or 'not Python'}"
            )
            continue
        pieces = [p for p in pieces if p.endswith(".py")]
        if not pieces:
            notes.append(
                f"check-file-size: the split of {old} was not judged: no "
                "Python file was added under its directory"
            )
            continue
        try:
            found, unread = _judge(fork, old, pieces)
        except (SyntaxError, UnicodeDecodeError) as exc:
            notes.append(
                f"check-file-size: the split of {old} was not judged: a file "
                f"of the split could not be parsed ({exc})"
            )
            continue
        refusals += found
        notes.append(
            f"check-file-size: judged the split of {old} into "
            f"{', '.join(pieces)}: {len(found)} refusal(s)"
        )
        if unread:
            notes.append(
                f"check-file-size: the split of {old}: not read as callers, "
                f"since they could not be parsed: {', '.join(unread)}"
            )
    return refusals, notes


def _judge(fork, old, pieces):
    """`(refusals, unread)`: the split's refusals, and the files that could
    not be parsed and so were not read as callers."""
    out, unread = [], []
    old_before = _defined(_parse(old, _git("show", f"{fork}:{old}")))
    old_now = _defined(_parse(old)) if Path(old).is_file() else set()
    where = {}
    for piece in pieces:
        for name in _defined(_parse(piece)) & old_before - old_now:
            where.setdefault(name, piece)
    split = [p for p in [old, *pieces] if Path(p).is_file()]
    listed = _git("ls-files", "-co", "--exclude-standard", "-z", "--", "*.py")
    for path in filter(None, listed.split("\0")):
        if path in split or not Path(path).is_file():
            continue
        try:
            tree = _parse(path)
        except (SyntaxError, UnicodeDecodeError):
            unread.append(path)
            continue
        out.extend(
            f"{path}: still imports {name} from {old}, which now lives "
            f"in {where[name]}; import it from the piece"
            for name in _names_from(path, tree, old)
            if name in where
        )
    for path in split:
        tree = _parse(path)
        for other in split:
            if other == path:
                continue
            out.extend(
                f"{path}: imports the private name {name} from {other}; "
                f"both are pieces of the split of {old}, so make it "
                "public or keep it with its user"
                for name in _names_from(path, tree, other)
                if name.startswith("_") and not name.endswith("__")
            )
    return out, unread
