"""The `--git-hook-bypass` reader of block-footguns.py (#2421): the
commit-identity guard is a git hook."""

import re
from pathlib import Path

from footgun_shell import MAX_DEPTH, SHELLS, launched, scan_commands, strip_heredocs

# git's global options whose value is the next word.
GIT_GLOBAL_TAKES_VALUE = {
    "-C",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--exec-path",
}
# `git commit` options whose value is the next word, so a `-n` there is text.
# The short ones: a required value (`-m x`, `-mx`), or an optional one that
# can only be attached (`-Skey`).
COMMIT_SHORT_VALUE = "mFcCt"
COMMIT_SHORT_ATTACHED = "Su"
COMMIT_LONG_VALUE = {
    "--message",
    "--file",
    "--reuse-message",
    "--reedit-message",
    "--template",
    "--author",
    "--date",
    "--fixup",
    "--squash",
    "--trailer",
    "--cleanup",
    "--pathspec-from-file",
}
# The verbs that take `--no-verify`. On any other (`log -S`, `grep -e`) the
# word is what is being looked for.
NO_VERIFY_VERBS = {"commit", "push", "merge", "pull", "rebase", "am"}
# The verbs that run a hook a `core.hooksPath` override would skip. Source:
# githooks(5), git 2.43, which names post-checkout (checkout, switch, clone,
# worktree add), pre-auto-gc, sendemail-validate and the p4 hooks. It does not
# name cherry-pick or revert: a probe with a logging hooks directory showed
# both run prepare-commit-msg and post-commit. `reference-transaction` and
# `post-index-change` are left out: nearly every command fires them.
HOOK_VERBS = NO_VERIFY_VERBS | {
    "cherry-pick",
    "revert",
    "checkout",
    "switch",
    "clone",
    "worktree",
    "gc",
    "send-email",
    "p4",
}
MERGE_ADVICE = (
    "; to test a merge without hooks use `git merge --no-commit`, which makes "
    "no commit, or the plain `git merge --no-edit`"
)
HOOKS_KEY = "core.hookspath"  # git config keys are case-insensitive
HOOKS_ENV = re.compile(
    r"GIT_CONFIG_(KEY_\d+=core\.hookspath$|PARAMETERS=.*core\.hookspath)", re.I
)


def git_call(words):
    """(global `-c` settings, verb, args) when `words` run git, else None."""
    words = launched(words)
    if not words or Path(words[0]).name not in ("git", "git.exe"):
        return None
    settings, i = [], 1
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        if w in ("-c", "--config-env"):
            settings += words[i + 1 : i + 2]
            i += 1
        elif w.startswith("-c"):  # attached: `-ckey=value`
            settings.append(w[2:])
        elif w.startswith("--config-env="):
            settings.append(w.partition("=")[2])
        elif w in GIT_GLOBAL_TAKES_VALUE:
            i += 1
        i += 1
    if i >= len(words):
        return None
    return settings, words[i], words[i + 1 :]


def skips_hooks(verb, args):
    """The word of `args` that turns the hooks off: `--no-verify`, or any
    abbreviation git takes for it, and `-n` on `commit` (on `push` it is a dry
    run)."""
    if verb not in NO_VERIFY_VERBS:
        return None
    is_value = False  # the word is the previous option's argument
    for w in args:
        if is_value:
            is_value = False
        elif w == "--":
            return None
        elif len(w) >= len("--no-veri") and "--no-verify".startswith(w):
            return w
        elif verb != "commit":
            is_value = w in ("-m", "-o", "--message", "--push-option")
        elif w in COMMIT_LONG_VALUE:
            is_value = True
        elif re.match(r"-[^-]", w):
            for i, c in enumerate(w[1:], 1):
                if c == "n":
                    return w
                if c in COMMIT_SHORT_VALUE:  # the rest of the word, else the next
                    is_value = i == len(w) - 1
                    break
                if c in COMMIT_SHORT_ATTACHED:
                    break
    return None


def alias_bypass(setting, value, depth):
    """What the git alias `setting` = `value` would skip, or None."""
    if not setting.lower().startswith("alias.") or depth >= MAX_DEPTH:
        return None
    script = value[1:] if value.startswith("!") else f"git {value}"
    return hook_bypass(script, depth + 1)


def config_write(args):
    """(key, value) when `git config <args>` sets a value, else None."""
    words = args[1:] if args[:1] == ["set"] else args
    if args[:1] in (["get"], ["unset"]) or any(
        a.startswith(("--get", "--unset")) for a in words
    ):
        return None
    plain = [a for a in words if not a.startswith("-")]
    return (plain[0], plain[1]) if len(plain) > 1 else None


def hook_bypass(command, depth=0):
    """What in `command` skips the git hooks, or None."""
    runs_hooks, override, shell_stdin = False, None, False
    for words, _, stdin, _ in scan_commands(strip_heredocs(command)):
        rest = launched(words)
        name = Path(rest[0]).name if rest else ""
        shell_stdin = shell_stdin or (stdin and name in SHELLS)
        if name == "eval" and depth < MAX_DEPTH:
            found = hook_bypass(" ".join(rest[1:]), depth + 1)
            if found:
                return found
        override = override or next((w for w in words if HOOKS_ENV.match(w)), None)
        call = git_call(words)
        if not call:
            continue
        settings, verb, args = call
        keys = [c.partition("=")[0].lower() for c in settings]
        for setting in settings:
            key, _, value = setting.partition("=")
            found = alias_bypass(key, value, depth)
            if found:
                return found
        advice = MERGE_ADVICE if verb == "merge" else ""
        flag = skips_hooks(verb, args)
        if flag:
            return f"git {verb} {flag}{advice}"
        if verb in HOOK_VERBS and (verb != "worktree" or args[:1] == ["add"]):
            runs_hooks = True
            if HOOKS_KEY in keys:
                return f"a {HOOKS_KEY} override on git {verb}{advice}"
        write = config_write(args) if verb == "config" else None
        if write:
            if write[0].lower() == HOOKS_KEY:
                return "a git config write of core.hooksPath"
            found = alias_bypass(*write, depth)
            if found:
                return found
    if runs_hooks and override:
        return f"a {HOOKS_KEY} override in the environment"
    # A heredoc fed to a shell is commands, not data.
    body = command.partition("\n")[2]
    if shell_stdin and body and depth < MAX_DEPTH:
        return hook_bypass(body, depth + 1)
    return None
