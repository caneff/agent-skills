"""Guard 7 of block-footguns.py (`gh run watch` / `gh pr checks --watch`
below a 30 s interval, #3050). Its rules are in that docstring."""

import re

from footgun_pkill import args_of
from footgun_shell import (
    MAX_DEPTH,
    launched,
    scan_commands,
    shell_c_call,
    strip_heredocs,
)

MIN_INTERVAL = 30
# gh options, before the subcommand words, whose value is the next word.
GH_VALUE = {"-R", "--repo"}


def _subcommand(args):
    """(the first two subcommand words, every option and word after them) of
    gh's arguments. An option may sit between the words (`gh run -R o/r
    watch`), so options are skipped while the words are collected."""
    names, i = [], 0
    while i < len(args) and len(names) < 2:
        a = args[i]
        i += 1
        if a in GH_VALUE:
            i += 1
        elif not a.startswith("-"):
            names.append(a)
    return names, args[i:]


def _interval(opts):
    """The interval these options set: an int, None when absent, or the
    unparsable text. The last one wins, as in gh."""
    value, i = None, 0
    while i < len(opts):
        a = opts[i]
        i += 1
        if a == "--":
            break
        m = re.fullmatch(r"(?:--interval=|-i=?)(.*)", a)
        if m and m.group(1):
            value = m.group(1)
        elif a in ("-i", "--interval"):
            value = opts[i] if i < len(opts) else ""
            i += 1
    if value is None:
        return None
    return int(value) if re.fullmatch(r"\d+", value) else value


def _watches(names, opts):
    if any(o in ("-h", "--help") for o in opts):
        return False
    if names == ["run", "watch"]:
        return True
    return names == ["pr", "checks"] and any(
        o == "--watch" or (o.startswith("--watch=") and o[8:] not in ("false", "0"))
        for o in opts
        if o != "--"
    )


def fast_watch(command, depth=0):
    """(`gh run watch` or `gh pr checks --watch`, why it is refused) for the
    first such command in `command` whose interval is absent, below 30 or not
    a number, else None."""
    if "gh" not in re.sub(r"""[\\'"]""", "", command):
        return None
    for words, _, _, _ in scan_commands(strip_heredocs(command)):
        # scan_commands reads a `bash -c` script, but not one behind job-run.
        call = shell_c_call(launched(words))
        if call and depth < MAX_DEPTH and (hit := fast_watch(call[2], depth + 1)):
            return hit
        args = args_of(words, "gh")
        if args is None:
            continue
        names, opts = _subcommand(args)
        if not _watches(names, opts):
            continue
        n = _interval(opts)
        what = "gh run watch" if names[0] == "run" else "gh pr checks --watch"
        if n is None:
            return what, "has no -i/--interval, so it polls every 3-10 s"
        if not isinstance(n, int):
            return what, f"has interval {n!r}, which is not a whole number of seconds"
        if n < MIN_INTERVAL:
            return what, f"has interval {n}, under {MIN_INTERVAL} s"
    return None
