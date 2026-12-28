"""Guard 8 of block-footguns.py (`systemd-analyze --user`). Its rules are in that docstring."""

import re
from footgun_pkill import args_of
from footgun_shell import scan_commands, strip_heredocs

# Which subcommands replace the socket, and how that was measured: guard 8.
REPLACING = {"verify", "condition"}
OWN_DIR = re.compile(r"XDG_RUNTIME_DIR=(?!\$XDG_RUNTIME_DIR$|\$\{XDG_RUNTIME_DIR\}$)(.+)")


def replaces_user_socket(command):
    """True when `command` runs `systemd-analyze --user verify|condition` and
    no command in the call gives XDG_RUNTIME_DIR a value of its own."""
    if "systemd-analyze" not in command:
        return False
    cmds = [w for w, _, _, _ in scan_commands(strip_heredocs(command))]
    if any(OWN_DIR.fullmatch(w) for words in cmds for w in words):
        return False
    for words in cmds:
        args = args_of(words, "systemd-analyze")
        if args is not None and "--user" in args and REPLACING & set(args):
            return True
    return False
