"""Guard 8 of block-footguns.py (`systemd-analyze --user`). Its rules are in that docstring."""

import re
from pathlib import Path

from footgun_pkill import args_of
from footgun_shell import scan_commands, strip_heredocs

# Which subcommands replace the socket, and how that was measured: guard 8.
REPLACING = {"verify", "condition"}
# The real runtime dir, spelled any way, is not a dir of its own.
OWN_DIR = re.compile(r"XDG_RUNTIME_DIR=(?!\$\{?XDG_RUNTIME_DIR|/run/user(?:/|$))(.+)")


def replaces_user_socket(command):
    """True when `command` runs `systemd-analyze --user verify|condition` and
    no command in the call gives XDG_RUNTIME_DIR a value of its own."""
    if "systemd-analyze" not in command:
        return False
    cmds = [w for w, _, _, _ in scan_commands(strip_heredocs(command))]
    # An `export` earlier in the call sets it for every later command; any other
    # assignment counts only in front of systemd-analyze itself.
    exported = any(
        words[:1] == ["export"] and any(OWN_DIR.fullmatch(w) for w in words)
        for words in cmds
    )
    for words in cmds:
        args = args_of(words, "systemd-analyze")
        if (
            args is None
            and Path(words[0]).name == "find"
            and "systemd-analyze" in words
        ):
            # `find ... -exec systemd-analyze ...`
            k = words.index("systemd-analyze")
            args = words[k + 1 :]
        if args is None or "--user" not in args or not REPLACING & set(args):
            continue
        before = words[: len(words) - len(args) - 1]
        if not exported and not any(OWN_DIR.fullmatch(w) for w in before):
            return True
    return False
