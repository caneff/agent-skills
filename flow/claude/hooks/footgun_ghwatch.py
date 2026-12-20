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
# gh's global options whose value is the next word.
GH_VALUE = {"-R", "--repo", "--hostname"}


def _subcommand(args):
    """(words naming the subcommand, the options after it) of gh's arguments."""
    names, rest, i = [], [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in GH_VALUE and not names:
            i += 1
        elif a.startswith("-") or len(names) >= 2:
            rest.append(a)
            rest.extend(args[i:])
            break
        else:
            names.append(a)
    return names, rest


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
    if names[:2] == ["run", "watch"]:
        return True
    return names[:2] == ["pr", "checks"] and any(
        o == "--watch" or (o.startswith("--w") and "--watch".startswith(o))
        for o in opts
        if o != "--"
    )


def fast_watch(command, depth=0):
    """The text of the first `gh run watch` or `gh pr checks --watch` in
    `command` whose interval is absent or below 30, else None."""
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
        if not isinstance(n, int) or n < MIN_INTERVAL:
            return " ".join(names[:2]) + (" --watch" if names[0] == "pr" else "")
    return None
