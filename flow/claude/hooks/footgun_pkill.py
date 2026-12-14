"""Guard 5 of block-footguns.py (`pkill -f`, #2626). Its rules are in that
docstring."""

import re
from pathlib import Path

from footgun_shell import (
    ASSIGNMENT,
    MAX_DEPTH,
    PREFIX,
    SHELLS,
    WRAPPER_ARG,
    WRAPPERS,
    launched,
    scan_commands,
    strip_heredocs,
)

# pkill's short options whose value is the rest of the word, else the next one.
PKILL_VALUE = set("dFgGPrstuU")


def matches_full_line(args):
    """True when these pkill arguments hold `-f` or `--full`."""
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            return False
        if a.startswith("--"):
            if len(a) > 2 and "--full".startswith(a):
                return True
        # `-HUP` is a signal, not a cluster with `-U` in it.
        elif a.startswith("-") and not re.fullmatch(r"-[A-Z0-9+]{2,}", a):
            for k, ch in enumerate(a[1:], 1):
                if ch == "f":
                    return True
                if ch in PKILL_VALUE:
                    if k == len(a) - 1:
                        i += 1
                    break
    return False


# Programs and keywords that run the command named after their options.
LAUNCHERS = PREFIX | WRAPPERS | {"setsid", "watch", "xargs", "job-run"}


def args_of(words, name):
    """The arguments of `name` when this simple command runs it, else None.
    Every word before it must be a launcher, an option, the word after an
    option (taken as its value), a number or an assignment, so
    `sudo -u root pkill` runs pkill and `timeout 5 grep pkill` does not."""
    after_option = False
    for i, w in enumerate(words):
        if Path(w).name == name:
            return words[i + 1 :]
        if w.startswith("-"):
            after_option = True
            continue
        if not (
            after_option
            or Path(w).name in LAUNCHERS
            or WRAPPER_ARG.match(w)
            or ASSIGNMENT.match(w)
        ):
            return None
        after_option = False
    return None


def full_match_kill(command, depth=0):
    """The lister that kills the shell: "pkill" when `command` runs `pkill -f`,
    "pgrep" when it runs `pgrep -f` beside a `kill`, else None."""
    if "pkill" not in (bare := re.sub(r"""[\\'"]""", "", command)) and (
        "pgrep" not in bare
    ):
        return None
    listed, kills, shell_stdin = False, False, False
    for words, _, stdin, _ in scan_commands(strip_heredocs(command)):
        args = args_of(words, "pkill")
        if args is not None and matches_full_line(args):
            return "pkill"
        args = args_of(words, "pgrep")
        listed = listed or (args is not None and matches_full_line(args))
        kills = kills or args_of(words, "kill") is not None
        rest = launched(words)
        shell_stdin = shell_stdin or (
            stdin and bool(rest) and Path(rest[0]).name in SHELLS
        )
    if listed and kills:
        return "pgrep"
    # A heredoc fed to a shell is commands, not data.
    body = command.partition("\n")[2]
    if shell_stdin and body and depth < MAX_DEPTH:
        return full_match_kill(body, depth + 1)
    return None
