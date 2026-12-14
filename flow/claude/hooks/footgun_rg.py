"""Guard 1 of block-footguns.py (a bare `rg`, #1860). Its rules are in that
docstring."""

import os
import re
from pathlib import Path

from footgun_shell import ASSIGNMENT, PREFIX, launched, prefix_of, scan_commands

# rg flags that take a value as their own word (the short ones, and the long
# ones given without `=`).
SHORT_VALUE = set("efgtTmACBjEMrd")


LONG_VALUE = {
    "--regexp",
    "--file",
    "--glob",
    "--iglob",
    "--type",
    "--type-not",
    "--type-add",
    "--max-count",
    "--after-context",
    "--before-context",
    "--context",
    "--threads",
    "--replace",
    "--max-columns",
    "--max-depth",
    "--maxdepth",
    "--max-filesize",
    "--encoding",
    "--colors",
    "--sort",
    "--sortr",
    "--engine",
    "--ignore-file",
    "--pre",
    "--pre-glob",
    "--path-separator",
    "--context-separator",
    "--dfa-size-limit",
    "--regex-size-limit",
    "--field-match-separator",
    "--field-context-separator",
    "--hyperlink-format",
}


PATTERN_FLAGS = {"--regexp", "--file"}


NO_SEARCH = {
    "--files",
    "--type-list",
    "--help",
    "-h",
    "--version",
    "-V",
    "--pcre2-version",
    "--generate",
}


def rg_is_bare(args):
    """True when these rg arguments name no path to search."""
    positionals, has_pattern_flag, i = 0, False, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in NO_SEARCH:
            return False
        if a == "--":
            positionals += len(args) - i
            break
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            has_pattern_flag |= name in PATTERN_FLAGS
            if name in LONG_VALUE and "=" not in a:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:], 1):
                if ch in SHORT_VALUE:
                    has_pattern_flag |= ch in "ef"
                    if k == len(a) - 1:
                        i += 1  # the value is the next word
                    break  # else the rest of the cluster is the value
        else:
            positionals += 1
    return positionals <= (0 if has_pattern_flag else 1)


# Prefix words after which bash itself still runs the next word, so a function
# of that name wins. Every other prefix or wrapper starts a program.
KEYWORDS = PREFIX - {"sudo", "env", "nohup", "exec", "command"}


def function_defined():
    """True when the script this harness's `BASH_ENV` names defines the `rg`
    function. Unset, unreadable or without it, no bare rg is safe."""
    path = os.environ.get("BASH_ENV")
    if not path:
        return False
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return bool(re.search(r"^\s*function rg\b", text, re.M))


def bare_rg(scan):
    """Why some bare rg in `scan` cannot reach the `rg` function, or None."""
    if not re.search(r"(^|[^A-Za-z0-9_.-])rg([^A-Za-z0-9_.-]|$)", scan):
        return None
    defined = function_defined()
    for words, piped, stdin, reads in scan_commands(scan):
        rest = launched(words)
        if not rest or Path(rest[0]).name != "rg":
            continue
        if piped or stdin or not rg_is_bare(rest[1:]):
            continue
        starters = [
            Path(w).name
            for w in prefix_of(words, rest)
            if w not in KEYWORDS and not ASSIGNMENT.match(w)
        ]
        if not defined:
            return "BASH_ENV here defines no `rg` function"
        if "xargs" in starters:
            return "xargs reads the harness's stdin, which never closes"
        if starters:
            return f"`{starters[0]}` starts it, so the `rg` function is skipped"
        if rest[0] != "rg":
            return "a path skips the `rg` function"
        if not reads:
            return "its shell reads no BASH_ENV, so it has no `rg` function"
    return None
