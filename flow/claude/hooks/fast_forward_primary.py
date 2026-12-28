"""PostToolUse(Bash) hook behind fast-forward-primary.sh: after a `git push` to
a repo's default branch, fast-forward that repo's primary checkout when it is
clean and on that branch. `merge-cleanup` does this for a PR landing; this
covers a direct push from a linked worktree. A command with no push prints
nothing; each push prints one additionalContext line: what moved, or why it
skipped. It never stashes, resets or switches branches; it always exits 0.

The command is read by the git guard's reader (git_guard_scan.py): where each
push runs is `placed()`'s answer, and a push it cannot place is a "could not
parse" note, never a sync of some other folder's repo."""

import json
import os
import re
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from footgun_shell import launched
from git_guard_scan import GIT, placed, pushes_of, split_heredocs, unit_of

UNPLAIN = re.compile(r"[\s$`()<>~\\*?\[{]")
# A launcher's option that moves the push: `-C`/`-D` alone, attached or in a cluster, and
# `--chdir`, abbreviated or not.
MOVES = re.compile(r"-[A-Za-z]*[CD].*|--ch.*")
OPTION_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
WHOLE_REPO = {"--all", "--mirror", "--tags", "--delete", "-d", "--prune"}


class Skip(Exception):
    pass


def git(directory, *args):
    run = subprocess.run(
        ["git", "-C", directory, *args], capture_output=True, text=True, check=False
    )
    return run.stdout.strip() if run.returncode == 0 else None


def emit(notes):
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": "fast-forward-primary: " + " | ".join(notes),
                }
            }
        )
    )


def pushes(unit):
    """The pushes that run: the guard reads `echo git push` as one too, to
    over-block, where this hook would sync for a push that never ran."""
    return [
        g
        for g in pushes_of(unit)
        if Path((launched(g.cmd.words) or [""])[0]).name in GIT
    ]


def parsed(push, unit, cwd):
    """(dir, remote, refspecs) of one push, or Skip saying why not."""
    if any(MOVES.fullmatch(w) for w in push.prefix):
        raise Skip("a launcher changes the directory the push runs in")
    directory = unit.lead or cwd
    for a, b in pairwise(push.opts):
        if a == "-C":
            if UNPLAIN.search(b):
                raise Skip("-C target")
            directory = os.path.realpath(Path(directory) / b)
            if not Path(directory).is_dir():
                raise Skip("-C target is not a directory")
    options = [o for o in push.opts if o.startswith("-") and o not in ("-C", "-c")]
    if options:
        raise Skip(f"git option {options[0]}")
    remote, specs, skip = "", [], False
    for w in push.args:
        if skip:
            skip = False
        elif UNPLAIN.search(w):
            raise Skip("an argument expands or redirects")
        elif w in WHOLE_REPO:
            raise Skip(f"{w}")
        elif w in OPTION_VALUES:
            raise Skip(f"{w} takes a separate value")
        elif w.startswith("-"):
            continue
        elif not remote:
            remote = w
        else:
            specs.append(w)
    return directory, remote, specs


def sync(directory, remote, specs):
    """The note for one push: what moved, or why nothing did."""
    if git(directory, "rev-parse", "--git-dir") is None:
        return f"skipped: {directory} is not a git checkout; nothing synced."
    up = git(directory, "rev-parse", "--abbrev-ref", "@{upstream}") or ""
    remote = remote or up.partition("/")[0] or "origin"
    if "/" in remote or ":" in remote:
        raise Skip(f"remote {remote} is a URL, not a name")
    current = git(directory, "symbolic-ref", "--short", "-q", "HEAD") or ""
    targets = []
    if not specs:
        if up:
            targets.append(up.partition("/")[2])
        elif current:
            targets.append(current)
        else:
            raise Skip("no refspec, no upstream and a detached HEAD")
    for s in specs:
        s = s.removeprefix("+")
        src, colon, dst = s.partition(":")
        dst = dst if colon else s
        if not src:
            raise Skip("a delete refspec")
        if dst == "HEAD":
            if not current:
                raise Skip("HEAD is detached")
            dst = current
        targets.append(dst.removeprefix("refs/heads/"))
    default = git(directory, "symbolic-ref", "--short", "-q", f"refs/remotes/{remote}/HEAD") or ""  # fmt: skip
    default = default.removeprefix(f"{remote}/")
    if not default:
        return f"skipped: could not resolve {remote}'s default branch (no refs/remotes/{remote}/HEAD); nothing synced."  # fmt: skip
    if default not in targets:
        return f"skipped: pushed {' '.join(targets)}, not the default branch {default}; primary checkout untouched."  # fmt: skip
    common = git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir") or ""  # fmt: skip
    if not common:
        return "skipped: could not read the git common dir; nothing synced."
    if not common.endswith("/.git"):
        return "skipped: no primary checkout (the repo is bare or its git dir is not .git); nothing synced."  # fmt: skip
    primary = common.removesuffix("/.git")
    if not Path(primary).is_dir():
        return f"skipped: primary checkout {primary} is gone; nothing synced."
    on = git(primary, "symbolic-ref", "--short", "-q", "HEAD") or ""
    if on != default:
        return f"skipped: primary checkout {primary} is on branch {on or '(detached)'}, not {default}; left alone."  # fmt: skip
    status = git(primary, "status", "--porcelain")
    if status is None:
        return f"skipped: could not read {primary}'s status; left alone."
    if status:
        return f"skipped: primary checkout {primary} is dirty; left alone."
    pull = subprocess.run(
        ["git", "-C", primary, "pull", "--ff-only", "-q", remote, default],
        capture_output=True,
        text=True,
        check=False,
    )
    if pull.returncode == 0:
        return f"fast-forwarded {primary} to {remote}/{default} ({git(primary, 'rev-parse', '--short', 'HEAD')})."  # fmt: skip
    first = (pull.stdout + pull.stderr).strip().split("\n")[0]
    return f"skipped: not a fast-forward or the pull failed in {primary}: {first}; left alone."  # fmt: skip


def notes_for(event):
    command = (event.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or "push" not in command:
        return []
    syntax = subprocess.run(
        ["bash", "-n", "-c", command], capture_output=True, check=False
    )
    if syntax.returncode:
        return ["skipped: could not parse the push command (bash reports a syntax error, so the push never ran); nothing synced."]  # fmt: skip
    text, fed = split_heredocs(command)
    units = [u for u in placed(unit_of(text, fed)) if pushes(u)]
    if not units:
        return []
    notes = []
    for u in units:
        if u.why or u.unsure or u.gitdir:
            why = u.why or "a shell is handed text, or a GIT_DIR-style variable or $'...'"  # fmt: skip
            notes.append(f"skipped: could not parse the push command ({why}); nothing synced.")  # fmt: skip
    if notes:
        return notes
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not Path(cwd).is_dir():
        return ["skipped: could not read the push's working directory from the event; nothing synced."]  # fmt: skip
    resp = event.get("tool_response")
    if not (
        isinstance(resp, dict)
        and any(isinstance(resp.get(k), str) for k in ("stdout", "stderr"))
    ):
        return ["skipped: could not read the push's result from the event; nothing synced."]  # fmt: skip
    output = f"{resp.get('stdout') or ''}\n{resp.get('stderr') or ''}"
    if re.search(r"\[(remote )?rejected\]|error: failed to push|^fatal:", output, re.M):
        return ["skipped: the push did not land; nothing synced."]
    for u in units:
        for push in pushes(u):
            try:
                notes.append(sync(*parsed(push, u, cwd)))
            except Skip as s:
                notes.append(f"skipped: could not parse the push command ({s}); nothing synced.")  # fmt: skip
    return notes


def main():
    raw = sys.stdin.read()
    try:
        event = json.loads(raw)
    except ValueError:
        if "push" in raw:
            emit(["could not run (the event is not JSON); nothing synced."])
        return 0
    notes = notes_for(event if isinstance(event, dict) else {})
    if notes:
        emit(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
