"""Ownership rules of git_guard.py: a merge, a PR create and a push, each gated
on whose repo it goes to (git_guard_owner.py), and a worker's PR route."""

import os
import re
from pathlib import Path

import git_guard_owner as own
import git_guard_walk as walk
from git_guard_scan import (
    Block, Unresolved, gh_of, git_of, is_create, is_merge, named_owners, repo_values, target,
)  # fmt: skip


def lookup_blocked(prefix, u):
    raise Block(f"BLOCKED: {prefix}could not verify ownership of {own.S.repo or 'this checkout'} ({own.S.err or 'no error text'}) — retry once it can be verified. This is a lookup failure, not a foreign repo.")  # fmt: skip


def unseen_note():
    return (
        f" ({own.S.err} — if it is yours, the gh token cannot see it.)"
        if own.S.err
        else ""
    )


def command_owners_are_owned(u):
    names = named_owners(u.cmds, u.unsure)
    return own.owners_are_owned(names) if names else 0


def gh_dir(u):
    """(dir, why): the checkout gh runs in, the session's or that of one
    leading `cd <absolute path> &&`; why when it cannot be told."""
    if not (u.cds or u.lead):
        return ".", ""
    if u.scan.handed:
        return None, "a cd beside text handed to a shell"
    if any(st.after == "&" for st in walk.statements(u.text)):
        return None, "a cd beside a background '&'"
    try:
        return target(None, u)[0], ""
    except Unresolved as e:
        return None, str(e)


def each_names_its_repo(cmds):
    return all(named_owners([c]) for c in cmds)


def judge(u, cmds, kind):
    """0 owned, 1 not, 2 lookup failed, 3 base untold (why in `why`)."""
    own.reset()
    why = ""
    if kind == "create":
        if any("$" in v or "`" in v for v in repo_values(u.cmds, u.unsure)):
            return 3, "a shell expansion in the repo it names"
        if rc := command_owners_are_owned(u):
            return rc, ""
        if each_names_its_repo(cmds):
            return 0, ""
        d, why = gh_dir(u)
        return (3, why) if d is None else (own.default_bases_are_owned(d), "")
    if each_names_its_repo(cmds):
        rc = own.origin_base_is_owned(".")
    else:
        d, why = gh_dir(u)
        if d is None:
            return 3, why
        rc, why = own.merge_base_is_owned(d)
    return (rc, why) if rc else (command_owners_are_owned(u), "")


def check_pr(u, kind):
    cmds = [c for c in u.cmds if (is_create if kind == "create" else is_merge)(c)]
    if not cmds:
        return
    rc, why = judge(u, cmds, kind)
    verb, opens = (
        ("create", "opens a PR") if kind == "create" else ("merge", "merges a PR")
    )
    if rc == 2:
        lookup_blocked(f"'{u.command}' {opens}; ", u)
    if rc == 3:
        if kind == "merge":
            raise Block(f"BLOCKED: '{u.command}' merges a PR, and this guard cannot tell its base ({why}). Run it from the checkout itself, or as 'cd <absolute path> && gh pr merge <n> --repo <owner>/<name>' with a literal path and no other cd, or hand the user the exact '! gh pr merge ...' line.")  # fmt: skip
        raise Block(f"BLOCKED: '{u.command}' opens a PR, and this guard cannot tell its base ({why}). Run it from the checkout itself, or as 'cd <absolute path> && gh pr create --repo <owner>/<name> ...' with a literal path, '--repo' unquoted on the 'gh pr create' and no other cd, or hand the user the exact '! gh pr create ...' line.")  # fmt: skip
    if rc:
        if kind == "merge":
            raise Block(f"BLOCKED: '{u.command}' merges a PR on a repo you don't own.{unseen_note()} That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh pr merge ...' line to run themselves. Do not attempt it yourself.")  # fmt: skip
        raise Block(f"BLOCKED: '{u.command}' opens a PR on {own.S.repo}, a repo you don't own.{unseen_note()} That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh pr create --repo <base> --head <owner>:<branch> --title ... --body ...' line, title and body drafted, to run in their own shell. Do not attempt it yourself.")  # fmt: skip


def worker_checkout(directory):
    """What makes `directory` a worker's: its worktree, or an implement-<n> branch."""
    top = own.git_out(directory, "rev-parse", "--show-toplevel")
    if top is None:
        return None
    if (
        "/.claude/worktrees/" in top + "/"
        or "/.gemini/antigravity-cli/worktrees/" in top + "/"
    ):
        return top
    branch = own.git_out(directory, "branch", "--show-current") or ""
    return f"branch {branch}" if re.fullmatch(r"implement-[0-9]+", branch) else None


def check_worker_pr(u):
    """A worker's PR goes through implement/pr_tail.py, which refuses a body
    with no `Door:` line and runs its `gh` in a process this hook does not read."""
    if not any(is_create(c) for c in u.cmds):
        return
    at = worker_checkout(".")
    if not at:
        d, why = gh_dir(u)
        if d is None:
            raise Block(f"BLOCKED: '{u.command}' opens a PR, and this guard cannot tell where gh runs ({why}), so it could be a worker's. Run it from the checkout itself, or as 'cd <absolute path> && gh pr create ...' with a literal path and no other cd.")  # fmt: skip
        at = d != "." and worker_checkout(d)
    if at:
        raise Block(f"BLOCKED: '{u.command}' opens a PR from a worker workspace ({at}) without the Door check. Write the body file (implement/references/pr.md § The PR), then run: python3 ~/.agents/skills/implement/pr_tail.py --title \"<title>\" --ticket <n> [--ticket <m>...] [--body-file <path>]")  # fmt: skip


def push_remote(args):
    """The repository a push names: the first word that is no option, no
    option's value, or the value of `--repo`."""
    skip = False
    for i, w in enumerate(args):
        if skip:
            skip = False
        elif w.startswith("--repo="):
            return w[7:]
        elif w == "--repo":
            return args[i + 1] if i + 1 < len(args) else ""
        elif w in ("-o", "--push-option", "--receive-pack", "--exec"):
            skip = True
        elif not w.startswith("-"):
            return w
    return ""


def push_urls(g, u):
    """(urls, remote name) a push sends to: the remote named, else the branch's
    pushRemote, remote.pushDefault, the branch's remote, then origin (git's own
    order). Unresolved says why not."""
    top = target(g, u)[0]
    word = push_remote(g.args)
    if "$" in word or "`" in word:
        raise Unresolved(f"the remote is a shell expansion, '{word}'")
    if not word:
        branch = own.git_out(top, "symbolic-ref", "-q", "--short", "HEAD")
        word = (
            branch and own.git_out(top, "config", f"branch.{branch}.pushRemote")
        ) or ""
        word = word or own.git_out(top, "config", "remote.pushDefault") or ""
        word = (
            word
            or (branch and own.git_out(top, "config", f"branch.{branch}.remote"))
            or ""
        )
        word = word or "origin"
    urls = own.git_out(top, "remote", "get-url", "--push", "--all", word)
    if urls is not None:
        return urls.splitlines(), word
    # Not a configured remote: a URL or a path, `insteadOf` applied as git does.
    if word == "." or "/" in word or ":" in word:
        return [own.git_out(top, "ls-remote", "--get-url", word) or word], ""
    raise Unresolved(f"'{word}' is no remote configured in {top}, nor a URL or a path")


def check_push(u):
    for c in u.cmds:
        g = git_of(c)
        if not g or g.verb != "push":
            continue
        own.reset()
        remote, rc = "", 0
        try:
            urls, remote = push_urls(g, u)
            for url in urls:
                if rc := own.url_is_owned(url):
                    break
        except Unresolved as e:
            raise Block(f"BLOCKED: '{u.command}' pushes, and this guard cannot tell where to ({e}). Give the push as 'git -C <absolute path> push <remote> <branch>' with a configured remote, and no comment or shell expansion, and no cd but a leading 'cd <absolute path> &&' (or 'cd ~/<path> &&').")  # fmt: skip
        if rc == 2:
            lookup_blocked("", u)
        if rc:
            via = f", through remote '{remote}'" if remote else ""
            raise Block(f"BLOCKED: pushing to a repo you don't own.{unseen_note()} This push goes to {own.S.repo}{via}. Hand the user the exact '! git push -u <remote> <branch>' line and a drafted '! gh pr create ...' line to run in their own shell — the outward-facing step is theirs, not yours.")  # fmt: skip
