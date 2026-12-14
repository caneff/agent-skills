"""Guard 4 of block-footguns.py (replacing the settings.json symlink, #2047).
Its rules are in that docstring."""

import os
from pathlib import Path

from footgun_shell import scan_commands, strip_prefix

HOME_FORMS = ("~/", "$HOME/", "${HOME}/")


def is_settings_link(word):
    """True when `word` spells ~/.claude/settings.json (text only: realpath
    would resolve the link, and the real file is the allowed target)."""
    home = str(Path("~").expanduser())
    for form in HOME_FORMS:
        if word.startswith(form):
            word = home + "/" + word[len(form) :]
            break
    return os.path.normpath(word) == str(Path(home) / ".claude" / "settings.json")


def in_place_flag(arg, value_flags):
    """True when a short-option cluster or `--in-place` asks for in-place edit.
    `value_flags` are the letters whose value is the rest of the cluster
    (`-es/i/x/`, `-Mstrict`), so an `i` after one is text, not the flag."""
    if arg.startswith("--"):
        return arg.split("=", 1)[0] == "--in-place"
    if not arg.startswith("-") or len(arg) < 2:
        return False
    for ch in arg[1:]:
        if ch == "i":
            return True
        if ch in value_flags:
            return False
    return False


def destinations(args):
    """The paths a mv/install/ln/cp writes: the last operand, plus each source's
    name inside it in case it is a directory, or each source's name inside the
    `-t DIR` directory (`-t` may sit in a cluster, `-vt DIR`)."""
    ops, target, i = [], None, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            ops += args[i:]
            break
        if a in ("-t", "--target-directory"):
            target = args[i] if i < len(args) else None
            i += 1
        elif a.startswith("--target-directory="):
            target = a.split("=", 1)[1]
        elif a.startswith("-") and not a.startswith("--") and "t" in a[1:]:
            rest = a[a.index("t", 1) + 1 :]
            if rest:
                target = rest
            else:
                target = args[i] if i < len(args) else None
                i += 1
        elif a.startswith("-") and len(a) > 1:
            continue
        else:
            ops.append(a)
    if target is not None:
        return [target.rstrip("/") + "/" + Path(o).name for o in ops]
    if len(ops) < 2:
        return []  # a lone operand is a source (`ln -s x` links in the cwd)
    last = ops[-1]
    return [last] + [last.rstrip("/") + "/" + Path(o).name for o in ops[:-1]]


def replaces_settings_link(scan):
    """True when a command in `scan` replaces the settings.json symlink."""
    if "settings.json" not in scan:
        return False
    for words, _, _, _ in scan_commands(scan):
        words = strip_prefix(words)
        if not words:
            continue
        name, args = Path(words[0]).name, words[1:]
        if name in ("mv", "install", "ln"):
            hit = any(is_settings_link(d) for d in destinations(args))
        elif name == "cp":
            hit = "--remove-destination" in args and any(
                is_settings_link(d) for d in destinations(args)
            )
        elif name == "sed":
            hit = (
                any(in_place_flag(a, "efl") for a in args)
                and "--follow-symlinks" not in args
                and any(is_settings_link(a) for a in args)
            )
        elif name == "perl":
            hit = any(in_place_flag(a, "eEMmIxdDF") for a in args) and any(
                is_settings_link(a) for a in args
            )
        else:
            hit = False
        if hit:
            return True
    return False
