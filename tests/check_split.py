"""The split check of the file-size gate (#2779): when a change takes a file
from over the cap on the base to under it (or deletes it) and adds files
beside it, those files are the split's pieces, and two mistakes that can be
counted are refused:

1. a caller left on the old path: a name now defined in a piece is still
   imported from the old file by another file (a test file counts);
2. a private name crossing pieces: one file of the split imports an
   underscore-prefixed name from another.

Languages read: Python only (`import`/`from ... import` and `module.name`
attribute use, by the module's file stem and dotted path). A split of another
language is reported as not judged, with the reason, and does not fail.
Any other change is not judged and prints nothing."""

import ast
import subprocess
from pathlib import Path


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


def _points_at(importer, node, target):
    """Whether the `from`/`import` module of `node`, written in `importer`,
    names the file `target`."""
    parts = (node.module or "").split(".") if isinstance(node, ast.ImportFrom) else None
    return parts is not None and _module_is(importer, node.level, parts, target)


def _module_is(importer, level, parts, target):
    stem = Path(target).stem
    if level:
        base = Path(importer).parent
        for _ in range(level - 1):
            base = base.parent
        return (base.joinpath(*parts)).with_suffix(".py").as_posix() == target
    dotted = Path(target).with_suffix("").parts
    return parts[-1] == stem and tuple(parts) == dotted[len(dotted) - len(parts) :]


def _imports(path, tree, target):
    """`(names, aliases)`: names `path` imports from `target`, and the local
    names bound to `target` itself."""
    names, aliases = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if _points_at(path, node, target):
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


def _parse(path, text=None):
    return ast.parse(Path(path).read_text() if text is None else text)


def split_report(fork, cap):
    """`(refusals, notes)` for the change from `fork` to the working tree."""
    added, gone, modified, renamed = _changes(fork)
    shrunk = []
    for old in dict.fromkeys([*gone, *modified]):
        before = _size_at(fork, old)
        file = Path(old)
        if (
            before
            and before > cap
            and (not file.exists() or file.stat().st_size <= cap)
        ):
            shrunk.append(old)
    refusals, notes = [], []
    for old in shrunk:
        pieces = [
            p
            for p in added + [n for n, o in renamed.items() if o == old]
            if Path(p).parent == Path(old).parent and Path(p).is_file() and p != old
        ]
        if not pieces:
            continue
        if Path(old).suffix != ".py" or any(Path(p).suffix != ".py" for p in pieces):
            notes.append(
                f"check-file-size: the split of {old} was not judged: only Python "
                f"splits are read, and it is {Path(old).suffix or 'not Python'}"
            )
            continue
        try:
            found = _judge(fork, old, pieces)
            refusals += found
            notes.append(
                f"check-file-size: judged the split of {old} into "
                f"{', '.join(pieces)}: {len(found)} refusal(s)"
            )
        except (SyntaxError, UnicodeDecodeError) as exc:
            notes.append(
                f"check-file-size: the split of {old} was not judged: a file "
                f"could not be parsed ({exc})"
            )
    return refusals, notes


def _judge(fork, old, pieces):
    out = []
    old_before = _defined(_parse(old, _git("show", f"{fork}:{old}")))
    old_now = _defined(_parse(old)) if Path(old).is_file() else set()
    where = {}
    for piece in pieces:
        for name in _defined(_parse(piece)) & old_before - old_now:
            where.setdefault(name, piece)
    split = [p for p in [old, *pieces] if Path(p).is_file()]
    listed = _git("ls-files", "-co", "--exclude-standard", "-z", "--", "*.py")
    for path in filter(None, listed.split("\0")):
        if path == old or not Path(path).is_file():
            continue
        try:
            tree = _parse(path)
        except (SyntaxError, UnicodeDecodeError):
            continue
        names, aliases = _imports(path, tree, old)
        used = [
            n.attr
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)
            and n.value.id in aliases
        ]
        out.extend(
            f"{path}: still imports {name} from {old}, which now lives "
            f"in {where[name]}; import it from the piece"
            for name in dict.fromkeys(names + used)
            if name in where
        )
    for path in split:
        tree = _parse(path)
        for other in split:
            if other == path:
                continue
            names, aliases = _imports(path, tree, other)
            used = [
                n.attr
                for n in ast.walk(tree)
                if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name)
                and n.value.id in aliases
            ]
            out.extend(
                f"{path}: imports the private name {name} from {other}; "
                f"both are pieces of the split of {old}, so make it "
                "public or keep it with its user"
                for name in dict.fromkeys(names + used)
                if name.startswith("_") and not name.endswith("__")
            )
    return out
