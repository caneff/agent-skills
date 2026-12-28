#!/usr/bin/env python3
"""Footgun guard (PreToolUse, Bash): refuse eight command shapes that destroy,
hang, get denied or skip permissions, and say what to run instead. Exit 2
with the reason on stderr blocks; every other path of the guard exits 0.

It is also the shell reader for three other hooks, each reading a command on
stdin: `--c-scripts` prints the `-c` scripts for flag-masked-exit.sh
(`script_records` gives the format), `--starts-job-run` exits 0 or 3 for
wrap-background-jobs.sh, and `--git-hook-bypass` exits 3 or 0 for
block-dangerous-git.sh.

1. A bare `rg` the shell function cannot reach. `rg <pattern>` with no path reads stdin
   when stdin is not a tty, and the harness's stdin is a socket, so the call hangs until
   its timeout (a controller sat mid-merge about 6 hours). The script `BASH_ENV` names
   defines an `rg` function that gives the real rg /dev/null, so a plain `rg` in a bash
   that reads `BASH_ENV` passes. Refused, when `rg` has no path operand and nothing
   supplies its stdin (a pipe into it, `<`, `<<<`, a heredoc): another program starts it
   (`xargs`, `env`, `timeout`, `job-run`), it is a path (`/usr/bin/rg`), its shell reads
   no `BASH_ENV` (`sh -c`, `bash -p`, `env -i bash`, or after `unset BASH_ENV` or a
   `POSIXLY_CORRECT=`), or this harness's `BASH_ENV` defines no such function
   (Antigravity). `--files` and the version/help flags never read stdin, so they pass.

2. A truncate-then-read `open()`. `open(p,'w').write(open(p).read())` empties p when the
   first `open` runs, before the read. Refused when a write-mode `open(P, ...)` is
   followed in the same statement (a `with` header's statement includes its body) by a
   reading `open(P ...)` of the same literal argument. A read of a differently spelled
   path, or after the statement ends, is not seen: this guard stops a drifting agent,
   not a determined one.

3. A backtick command substitution. Claude Code's built-in safety check cannot parse the
   legacy form, so it refuses the whole call as a possible dangerous `rm` even when
   nothing is removed. Refused wherever bash would run the pair; a backtick in single
   quotes, a quoted-delimiter heredoc, a comment or after a backslash is text and passes.

4. A command that replaces the `~/.claude/settings.json` symlink. That path links into
   `flow/claude/settings.json`; `mv`, `install`, `ln`, `cp --remove-destination` and
   `sed -i` / `perl -i` (without sed's `--follow-symlinks`) put a plain file where the
   link was and detach the live config from the repo. The destination counts written
   literally, as `~/`, `$HOME/` or `${HOME}/`, or as the `~/.claude` directory a
   `settings.json` is moved into. Plain `cp`, a redirect, and any edit
   of the real file write through the link and pass. A relative spelling after a `cd` is
   not seen.

5. `pkill -f`. It matches whole command lines, and the shell running the call holds the
   pattern in its own, so it kills that shell (exit 144). Refused as `-f`, alone or in a
   cluster, or `--full`, behind a launcher or in a heredoc fed to a shell too, and so
   is a `pgrep -f` in a call that also runs `kill`, which signals the same shell. A
   `pgrep -f` that only lists passes.

6. A permission-skipping flag: `--dangerously-skip-permissions`, or `--permission-mode` or
   `defaultMode` set to `bypassPermissions`, anywhere in the command, quoted text and
   heredoc bodies included. It is checked before guard 3. `tests/permission_flag_test.py`
   is its broader counterpart for tracked code.

7. `gh run watch` or `gh pr checks --watch` with no `-i`/`--interval`, or one below 30.
   gh polls the shared REST budget every 3 s (10 s for `pr checks`), and two long watches
   used all 5,000 requests an hour and refused every agent. Read through the tokenizer, so
   a watch inside `job-run ... -- bash -c '...'` counts. A non-numeric interval is
   refused: it cannot be shown to be 30 or more. `--help` is not a watch.

8. `systemd-analyze --user verify` or `condition` (also under `find -exec`) with no `XDG_RUNTIME_DIR` of its own.
   Both replace `$XDG_RUNTIME_DIR/systemd/private` with a socket nobody listens on
   (systemd 255.4), and `job-run` reaches the user manager only through it, so every
   capped job is refused until `systemctl --user daemon-reexec`. Passes when the
   command is prefixed with an `XDG_RUNTIME_DIR` value other than the real one (`$XDG_RUNTIME_DIR…`, `/run/user/…`) (a prefix
   assignment, `env`) or an earlier `export` in the call sets one. The other subcommands tried (`calendar`, `timespan`,
   `timestamp`, `unit-paths`, `syscall-filter`, `exit-status`, `capability`,
   `inspect-elf`) leave the socket alone and pass; `security` and `dump` talk to the
   manager and were not shown to replace it.

A failure of the guard itself is said out loud (a systemMessage, exit 0): a guard that
crashed quietly would read as a command with nothing wrong in it. It does not block on its
own fault, since none of these shapes is a loss that justifies refusing every Bash call. A
`footgun_*` module that fails to import is such a fault: guard 6, which needs none of them,
still blocks, and the other guards do not run. The three reader modes exit 1 with the
traceback instead, since their exit 0 means "nothing found".
"""

import json
import re
import sys
from pathlib import Path

# The shim runs `python3 -I`, which leaves this directory off the path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# A module that fails to import is held for `main` to report, not left to exit
# 1 with a traceback, which Claude Code reads as a hook that does not block.
try:
    from footgun_analyze import replaces_user_socket
    from footgun_ghwatch import fast_watch
    from footgun_hook_bypass import hook_bypass
    from footgun_open import reads_after_truncate
    from footgun_pkill import full_match_kill
    from footgun_records import script_records, starts_job_run
    from footgun_rg import bare_rg
    from footgun_settings import replaces_settings_link
    from footgun_shell import scan_commands, strip_heredocs, strip_prefix
except Exception as e:  # SyntaxError too
    BROKEN = e
else:
    BROKEN = None


def backtick_bodies(scan):
    ticks = []
    for _ in scan_commands(scan, ticks=ticks):
        pass
    return ticks


def runs_python(scan):
    """True when some command in `scan` is a Python interpreter (`python3 -`,
    `uv run python`): only then is text shaped like `open(p,'w')` code. A
    commit message or an issue body that quotes the shape runs nothing."""
    for words, _, _, _ in scan_commands(scan):
        words = strip_prefix(words)
        if any(re.fullmatch(r"python[0-9.]*", Path(w).name) for w in words[:3]):
            return True
    return False


# Between the flag and its value: a space, `=`, quoting, escapes, or the `,`
# of an argv list; `defaultMode` is the same setting inside `--settings` JSON.
SKIPS_PERMISSIONS = re.compile(
    r"""--dangerously-skip-permissions"""
    r"""|(?:--permission-mode|defaultMode)[\s=:,\\"']+bypassPermissions"""
)


def main():
    if BROKEN and sys.argv[1:]:
        raise BROKEN
    if sys.argv[1:] == ["--c-scripts"]:
        # stdout: "<id>\0<flags>\0<shell>\0<text>\0" per record.
        for record in script_records(sys.stdin.read()):
            sys.stdout.write("".join(f"{field}\0" for field in record))
        return 0
    if sys.argv[1:] == ["--starts-job-run"]:
        return 0 if starts_job_run(sys.stdin.read()) else 3
    if sys.argv[1:] == ["--git-hook-bypass"]:
        found = hook_bypass(sys.stdin.read())
        if found:
            print(found)
            return 3
        return 0
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return 0
        command = (data.get("tool_input") or {}).get("command")
        if not isinstance(command, str):
            raise TypeError("tool_input.command is missing or not a string")
        if SKIPS_PERMISSIONS.search(command):
            print(
                f"BLOCKED: '{command[:200]}' holds a permission-skipping flag "
                "(flow/RULES.md: never pass one). Launch with `--permission-mode "
                "auto`. To only mention the flag, put the text in a file with "
                "the Write tool and pass the file.",
                file=sys.stderr,
            )
            return 2
        if BROKEN:
            raise BROKEN
        expanded = []
        scan = strip_heredocs(command, expanded)
        # The heredoc body of `python3 - <<EOF` is the code guard 2 must read,
        # so it scans the raw command, but only when a Python command runs.
        path = reads_after_truncate(command) if runs_python(scan) else None
        if path is not None:
            print(
                f"BLOCKED: '{command[:200]}' opens {path} for writing and reads it "
                "in the same statement. The write-mode open truncates the file "
                "before the read runs, so the file ends up empty. Read into a "
                "variable first, then write: `s = open(p).read()` then "
                "`open(p, 'w').write(f(s))`.",
                file=sys.stderr,
            )
            return 2
        why = bare_rg(scan)
        if why:
            print(
                f"BLOCKED: '{command[:200]}' runs rg with no path: {why}. rg would "
                "read the harness's stdin and hang until its timeout. Pass a path "
                "(`rg <pattern> .`) or use `git grep <pattern>`.",
                file=sys.stderr,
            )
            return 2
        if replaces_settings_link(scan):
            print(
                f"BLOCKED: '{command[:200]}' replaces ~/.claude/settings.json, "
                "which is meant to be a symlink to "
                "~/.agents/skills/flow/claude/settings.json: a plain file put "
                "there detaches the live config from the repo. Edit it in place "
                "instead: the Edit tool on the file, `cp` or a redirect "
                "(both write through the link), or `sed -i --follow-symlinks`.",
                file=sys.stderr,
            )
            return 2
        lister = full_match_kill(command)
        if lister:
            what = "pkill -f" if lister == "pkill" else "pgrep -f and kill"
            print(
                f"BLOCKED: '{command[:200]}' runs {what}: -f matches the "
                "shell running this call (its command line holds the pattern), "
                "so the kill takes it out. List first, in its own Bash call: `ps -eo "
                "pid,args --no-headers | grep '[p]attern'`. Then `kill <pid>` "
                "in another.",
                file=sys.stderr,
            )
            return 2
        watch = fast_watch(command)
        if watch:
            print(
                f"BLOCKED: '{command[:200]}' runs `{watch[0]}` and it {watch[1]}: "
                "it polls the shared 5,000-an-hour GitHub REST "
                "budget and starves every agent. Add `-i 60`.",
                file=sys.stderr,
            )
            return 2
        if replaces_user_socket(command):
            print(
                f"BLOCKED: '{command[:200]}' runs systemd-analyze --user verify or "
                "condition, which replaces $XDG_RUNTIME_DIR/systemd/private with a "
                "socket nobody listens on and cuts every job-run off from the user "
                "manager. Give it a runtime dir of its own: "
                "`XDG_RUNTIME_DIR=$(mktemp -d) systemd-analyze --user verify <unit>`. "
                "If it already ran: `systemctl --user daemon-reexec`.",
                file=sys.stderr,
            )
            return 2
        ticks = backtick_bodies(scan) if "`" in scan else []
        ticks += re.findall(r"(?<!\\)`([^`]*)`", "\n".join(expanded))
        if ticks:
            print(
                f"BLOCKED: '{command[:200]}' uses a backtick command substitution. "
                "Claude Code's built-in safety check cannot parse it and refuses "
                "the whole call as a possible dangerous rm, even when nothing is "
                "removed. Write each `cmd` as $(cmd), for example "
                f"`{ticks[0][:80]}` -> $({ticks[0][:80]}).",
                file=sys.stderr,
            )
            return 2
        return 0
    except Exception as e:
        print(
            json.dumps(
                {
                    "systemMessage": f"block-footguns.py: guard did not run: {type(e).__name__}: {e}"
                }
            )
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
