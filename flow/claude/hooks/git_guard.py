"""Git guardrails (PreToolUse, Bash), run by block-dangerous-git.sh. Narrow
guards; everything else is the agent's business. The command is read once, by
its words (git_guard_scan.py), and each rule judges those words:

  - PUSH is gated on OWNERSHIP of the repo it is sent to (the remote in git's
    own order), not on branch or file type. An owner that is the user's (the
    `gh` login, or one on common/owned-owners.txt) may be pushed to, default
    branch included, and a fork counts as itself, never as its parent. Anyone
    else's repo is blocked, and the agent hands the user the push and PR lines:
    the outward-facing step is the user's. A push whose target cannot be told
    is refused, and the ownership lookup FAILS CLOSED.
  - `gh pr create` is gated on the PR's base repo: every repo the command names,
    and every repo gh could default to when it names none. From a worker
    workspace (a `.claude/worktrees/` or agy worktree, or an `implement-<n>`
    branch) it is refused whatever its base: `implement/pr_tail.py` opens that
    one, after its `Door:` check.
  - `gh pr merge` (and `implement/pr_settle.py ... --merge`) is gated on the
    same OWNERSHIP: this checkout's base (a fork's parent, except a standalone
    fork, per flow/claude/WORKFLOW.md § Gate 1) and every repo the line names.
  - Setting the gh default (`gh repo set-default`, or a `git config` write of
    `gh-resolved`) is refused: it declares a fork standalone.
  - `git stash` that adds or takes an entry is refused in a linked worktree.
  - Skipping the git hooks is refused.
  - A forced `git worktree remove` is refused unless nothing is lost.
  - History/worktree destroyers and bare force-pushes stay blocked.
The user lands anything via the `!` prefix, which never passes through this hook.

Where a command runs: one literal leading `cd <absolute path> &&`, or, for a
push, a removal and a PR create, the walk of git_guard_walk.py. Text a shell is
handed is read as scripts too, which over-blocks and never lets one through.
Exit 3 with the reason on stderr is a block (python's own failures are 1 and
2); the shim turns that into the hook's exit 2 and every other status into a
refusal too."""

import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import git_guard_owner as own
from footgun_hook_bypass import hook_bypass
from footgun_shell import launched
from git_guard_pr import check_pr, check_push, check_worker_pr
from git_guard_scan import (
    Block,
    Cmd,
    Unresolved,
    checkout,
    gh_of,
    git_of,
    in_scratch,
    placed,
    shell_expands,
    split_heredocs,
    target,
    unit_of,
)  # fmt: skip

# ---- tree and history destroyers ------------------------------------------

PATTERNS = ("git ctm", "git-ctm", "git reset --hard", "reset --hard",
            "git clean -fd", "git clean -f", "git branch -D")  # fmt: skip
DOT = re.compile(r"\.(/\.?)*|:/\.?|:\(top\)|:")  # `:(top)` unquoted splits at the `(`
# "" for a verb with no value-taking short flag (no one-character flag equals it).
VALUE_SHORT = {"clean": "e", "branch": "u", "push": "o", "reset": ""}
VALUE_LONG = {
    "clean": {"--exclude"},
    "branch": {"--set-upstream-to"},
    "push": {"--repo", "--push-option", "--receive-pack", "--exec"},
    "reset": set(),
}


def flags_of(verb, args):
    """(short flag letters, long options, operands) of a git `verb`'s args."""
    short, long, operands, value = set(), [], [], False
    for i, w in enumerate(args):
        if value:
            value = False
        elif w == "--":
            operands += args[i + 1 :]
            break
        elif w.startswith("--"):
            long.append(w.partition("=")[0])
            value = w in VALUE_LONG[verb]
        elif w.startswith("-") and len(w) > 1:
            for j, c in enumerate(w[1:], 1):
                short.add(c)
                if c == VALUE_SHORT[verb]:
                    value = j == len(w) - 1
                    break
        else:
            operands.append(w)
    return short, long, operands


def has_long(long, name):
    """Is `name`, or an abbreviation git may take for it, among `long`?"""
    return any(len(o) > 2 and name.startswith(o) for o in long)


def forced_delete(short, long):
    return "D" in short or (
        ("d" in short or has_long(long, "--delete"))
        and ("f" in short or has_long(long, "--force"))
    )


def destroys(g):
    """`clean`, `branch`, `reset` or `push` when the git call `g` destroys work
    or forces a push, else None."""
    if g.verb not in VALUE_SHORT:
        return None
    short, long, operands = flags_of(g.verb, g.args)
    if g.verb == "clean":
        force = "f" in short or has_long(long, "--force")
        dry = ("n" in short or has_long(long, "--dry-run")) and not has_long(
            long, "--no-dry-run"
        )
        return "clean" if force and not dry else None
    if g.verb == "branch":
        return "branch" if forced_delete(short, long) else None
    if g.verb == "reset":
        return "reset" if has_long(long, "--hard") else None
    lease = any(o.startswith("--force-w") for o in long)
    plus = any(o.startswith("+") for o in operands)
    # `--force` exactly: git calls a shorter `--forc` ambiguous.
    return "push" if "f" in short or "--force" in long or (plus and not lease) else None


def safe_deletes(u):
    """Does every forced `git branch` delete the command runs name a branch
    whose tip a remote-tracking ref holds, so no commit is lost? Anything it
    cannot read is no."""
    if u.unsure or u.why or u.gitdir:
        return False
    found = [(c, g) for c in u.cmds if (g := git_of(c)) and destroys(g) == "branch"]
    if not found or any(c.kind != "top" for c, _ in found):
        return False
    for _, g in found:
        names = flags_of("branch", g.args)[2]
        directory = u.lead or str(Path.cwd())
        for d in g.dirs():
            if shell_expands(d):
                return False
            directory = d if d.startswith("/") else f"{directory}/{d}"
        if not names:
            return False
        for name in names:
            if name.startswith("-") or shell_expands(name):
                return False
            tip = own.git_out(
                directory,
                "rev-parse",
                "--verify",
                "-q",
                f"refs/heads/{name}^{{commit}}",
            )
            if not tip or not own.git_out(
                directory,
                "for-each-ref",
                "--contains",
                tip,
                "--count=1",
                "--format=x",
                "refs/remotes",
            ):
                return False
    return True


def check_discards(u):
    for c in u.cmds:
        g = git_of(c)
        if not g or g.verb not in ("checkout", "restore"):
            continue
        if g.verb == "restore" and "--staged" in g.args and "--worktree" not in g.args:
            continue
        if not any(DOT.fullmatch(a) for a in g.args):
            continue
        try:
            if in_scratch(*target(g, u)):
                continue  # `.scratch/` is throwaway by convention
        except Unresolved:
            pass
        raise Block(f"BLOCKED: '{u.command}' discards every uncommitted change under '.'. That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact line to run themselves. Do not attempt it yourself.")  # fmt: skip


def destroyer_blocked(u, pattern):
    hint = ""
    if pattern == "git branch -D":
        hint = " FIRST try 'git branch -d' (lowercase), which is allowed: git itself refuses it on an unmerged branch, so it deletes the safe ones and needs no hand-off. 'git branch -D <name>' with each name literal is allowed too once its tip is on a remote-tracking ref (push it first). Hand off only what both refuse."
    raise Block(f"BLOCKED: '{u.command}' matches protected pattern '{pattern}'. That part is the user's, not yours.{hint} HAND OFF: re-run the command without it, then give the user the exact '! {pattern} ...' line to run themselves. Do not attempt it yourself.")  # fmt: skip


def check_destroyers(u):
    """A destroyer whose own words spell one of PATTERNS: the refusal names the
    pattern, as it always has."""
    for pattern in PATTERNS:
        for c in u.cmds:
            if pattern.startswith("git") and pattern.endswith("ctm"):
                if pattern in " ".join(c.words):
                    destroyer_blocked(u, pattern)
                continue
            g = git_of(c)
            if not g or pattern not in " ".join(c.words[len(g.prefix) :]):
                continue
            kind = destroys(g)
            # A dry clean removes nothing, unless the words may be misread.
            if kind is None and g.verb == "clean" and u.unsure:
                kind = "clean"
            if kind == "branch" and safe_deletes(u):
                kind = None
            if kind:
                destroyer_blocked(u, pattern)


def check_flags(u):
    """The destroyers and the force-push no pattern spells, read by git's flags."""
    for c in u.cmds:
        g = git_of(c)
        kind = destroys(g) if g else None
        if kind == "branch" and safe_deletes(u):
            continue
        if kind == "push":
            raise Block(f"BLOCKED: bare force-push in '{u.command}' can destroy commits on origin. Use '--force-with-lease', or hand the user the exact '! git push --force ...' line.")  # fmt: skip
        if kind:
            what = {"clean": "a forced 'git clean'", "branch": "a forced 'git branch' delete", "reset": "a hard 'git reset'"}[kind]  # fmt: skip
            raise Block(f"BLOCKED: '{u.command}' runs {what}, read from git's flags. That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user that git call, its own options and all, as a '! ' line to run themselves. Do not attempt it yourself.")  # fmt: skip


# ---- forced worktree removal ----------------------------------------------


def forced_targets(args):
    """The targets of `worktree remove <args>` when it is forced, else None.
    git takes any abbreviation of `--force`, and `-ff` for a locked tree."""
    force, targets, options = False, [], True
    for word in args:
        if options and word == "--":
            options = False
        elif options and word.startswith("--"):
            force |= len(word) > 2 and "--force".startswith(word)
        elif options and word.startswith("-") and len(word) > 1:
            force |= "f" in word
        else:
            targets.append(word)
    return targets if force else None


def removals(c):
    """(git call, targets, why untold) per forced `git worktree remove` in `c`,
    `find -exec` and an expanded subcommand included."""
    run = launched(c.words)
    runs = [(c, None)]
    if run and Path(run[0]).name == "find":
        runs = []
        for i, w in enumerate(run):
            if w in ("-exec", "-execdir", "-ok", "-okdir"):
                runs.append(
                    (
                        Cmd(run[i + 1 :], False, False, c.kind, c.commented),
                        "find runs it",
                    )
                )
    for cmd, why in runs:
        g = git_of(cmd)
        if not g:
            continue
        expanded = None
        if g.verb == "worktree" and g.args[:1] == ["remove"]:
            args = g.args[1:]
        elif (g.verb == "worktree" and g.args and "$" in g.args[0]) or (
            "$" in g.verb and g.args[:1] == ["remove"]
        ):
            args, expanded = g.args[1:], "a subcommand the shell expands"
        else:
            continue
        targets = forced_targets(args)
        if targets is None:
            continue
        if any(w.startswith(("-C", "-D", "--chdir")) for w in g.prefix):
            why = why or "a prefix that changes directory"
        if any(Path(w).name == "xargs" for w in g.prefix):
            why = why or "xargs adds targets this guard cannot read"
        yield g, targets, why or expanded


def remove_unread(u, why, real=None):
    nxt = "Give 'git -C <absolute path> worktree remove --force <absolute path>' as a plain command if its form is the cause, else hand the user the exact '! ' line."
    if real:
        nxt = f"HAND OFF: give the user this line to run themselves: ! git worktree remove --force {shlex_quote(real)}"
    raise Block(f"BLOCKED: '{u.command}' forces a worktree removal, and this guard cannot tell that nothing would be lost ({why}). {nxt}")  # fmt: skip


def shlex_quote(s):
    """As bash's `printf %q` (shlex.quote would quote the path, and the line
    handed over is read back by Chris): a backslash before each character
    bash may read."""
    return re.sub(r"([^A-Za-z0-9_/.,:@%+=-])", r"\\\1", s)


def judge_removal(u, g, targets, why):
    if why:
        remove_unread(u, why)
    if u.why or u.gitdir:
        remove_unread(u, u.why or "a GIT_DIR-style variable or flag")
    directory = u.lead or str(Path.cwd())
    for d in g.dirs():
        if shell_expands(d):
            remove_unread(u, f"a -C path the shell expands, '{d}'")
        directory = d if d.startswith("/") else f"{directory}/{d}"
    if len(targets) != 1:
        remove_unread(u, f"{len(targets)} targets named")
    t = targets[0]
    if shell_expands(t):
        remove_unread(u, f"a path the shell expands, '{t}'")
    t = t if t.startswith("/") else f"{directory}/{t}"
    if not Path(t).exists():
        remove_unread(u, f"no such path, '{t}'", t)
    real = os.path.realpath(t)
    # git takes a unique path suffix among its own worktrees before it reads the
    # word as a path, so the path must be one of them.
    listed = (
        own.git_out(directory, "worktree", "list", "--porcelain") or ""
    ).splitlines()
    found = checkout(real)
    if f"worktree {real}" not in listed or not found or not found[1]:
        remove_unread(
            u, f"'{real}' is not a linked worktree of the repository git runs in", real
        )
    if in_scratch(*found):
        return
    status = own.git_out(
        real,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--ignore-submodules=none",
    )
    if status is None:
        remove_unread(u, f"git status failed in '{real}'", real)
    lines = status.splitlines()
    if not lines:
        return
    untracked = sum(1 for x in lines if x.startswith("??"))
    raise Block(f"BLOCKED: '{u.command}' would lose {len(lines) - untracked} changed and {untracked} untracked paths in {real}. That part is the user's, not yours. HAND OFF: give the user this line to run themselves: ! git worktree remove --force {shlex_quote(real)}")  # fmt: skip


def check_remove(u):
    for c in u.cmds:
        for g, targets, why in removals(c):
            if c.kind == "sub":
                remove_unread(u, "it sits in a substitution")
            if c.kind == "script":
                remove_unread(u, "it is handed to a shell")
            judge_removal(u, g, targets, why)


# ---- hooks, gh default, stash ---------------------------------------------


def check_bypass(command):
    found = hook_bypass(command)
    if found:
        advice = ""
        if "git merge" in found:
            advice = " To test a merge without making a commit, use 'git merge --no-commit'; to merge, plain 'git merge --no-edit', with the hooks on."
        raise Block(f"BLOCKED: '{command}' skips the git hooks ({found}), and the commit-identity guard is one. Run it without that; if a hook refuses, fix what it names.{advice} A legitimate other identity: COMMIT_IDENTITY_OVERRIDE=\"<why>\". Anything else is the user's: hand them the exact '! ' line.")  # fmt: skip


def check_gh_default(u):
    for c in u.cmds:
        gh, g = gh_of(c), git_of(c)
        sets = (
            bool(gh)
            and gh[:2] == ("repo", "set-default")
            and not {"-v", "--view"} & set(gh[2])
        )
        sets = sets or (bool(g) and g.verb == "config" and any("gh-resolved" in a for a in g.args) and not {"--get", "--get-regexp"} & set(g.args))  # fmt: skip
        if sets:
            raise Block(f"BLOCKED: '{u.command}' sets the gh default repo, which is what declares a fork standalone and loosens the merge check (WORKFLOW.md § Gate 1). That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh repo set-default <owner/name>' line to run themselves.")  # fmt: skip


def check_stash(u):
    """The stack lives in the common git dir: a push from a linked worktree
    lands on the stack every worktree and session shares, and a pop takes
    whichever entry is on top."""
    for c in u.cmds:
        g = git_of(c)
        if (
            not g
            or g.verb != "stash"
            or (g.args and g.args[0] in ("list", "show", "apply", "drop", "create"))
        ):
            continue
        try:
            _, linked = target(g, u)
            why = "changes the stash stack from a linked worktree" if linked else ""
        except Unresolved as e:
            why = f"changes the stash stack, and this guard cannot tell which checkout git runs in ({e}). Give 'git -C <absolute path> stash ...' with none of those"  # fmt: skip
        if why:
            raise Block(f"BLOCKED: '{u.command}' {why}. The stash stack is shared by every worktree and session, so a worker never changes it. Set the work aside with a WIP commit instead ('git add -A && git commit -m wip' takes untracked files too) and stack the fix commits on it. 'git stash list', 'show', 'apply' and 'drop' are allowed.")  # fmt: skip


# ---- entry ----------------------------------------------------------------


def command_of(raw):
    try:
        command = json.loads(raw)["tool_input"]["command"]
    except (ValueError, KeyError, TypeError):
        command = None
    if not isinstance(command, str):
        raise Block("BLOCKED: the hook input holds no .tool_input.command string, so this guard cannot scan the command.")  # fmt: skip
    return command


def guard(command):
    text, fed = split_heredocs(command)
    whole = unit_of(text, fed)
    whole.command = command
    check_discards(whole)
    check_destroyers(whole)
    units = placed(whole)
    for u in units:
        u.command = command
        check_remove(u)
    check_bypass(command)
    check_gh_default(whole)
    check_stash(whole)
    check_flags(whole)
    check_pr(whole, "merge")
    for u in units:
        check_pr(u, "create")
    for u in units:
        check_worker_pr(u)
    for u in units:
        check_push(u)


def main():
    try:
        guard(command_of(sys.stdin.read()))
    except Block as b:
        print(b, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
