"""Reads the command on stdin for block-dangerous-git.sh by its words, with
footgun_tokenize.py, so quoted text, comments and heredoc bodies are data.
Prints one answer line; the guard treats anything but the clean answer,
a crash included, as a hit.

  cd                  `cd` when the shell runs a cd or pushd, else `none`
  flags [--handed] [--no-branch]
                      `clean`, `branch`, `reset` or `push` for a git call whose flags
                      destroy work or force a push, else `none`. `--handed`
                      also reads each word holding blanks as a script;
                      `--no-branch` leaves a forced `git branch` delete out.
  branches            per forced `git branch` delete the shell runs, a line
                      `C<dir>` for each `git -C`, `N<name>` for each branch and
                      `E`; `X<why>` when a name cannot be read; then `OK`.
  drycleans           how many `git clean -f...` calls are dry runs
  repo-flags          the text, with each `-R` flag of a command that takes
                      `-R` for something else blanked
  walk                where each push, `git worktree` and `gh pr create` runs, as
                      NUL-ended fields (git_guard_walk.py)
"""

import sys
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from footgun_hook_bypass import git_call
from footgun_shell import MAX_DEPTH, launched, scan_commands
from footgun_tokenize import commands, tokenize
from git_guard_walk import walk

# Commands whose `-R` is recursion or the like, never gh's repo flag (#2939). A
# command not listed keeps its `-R`, so an unknown one can only over-block.
OTHER_DASH_R = {
    "chgrp",
    "chmod",
    "chown",
    "cp",
    "diff",
    "egrep",
    "fgrep",
    "grep",
    "ls",
    "rg",
    "rm",
}

# Per verb, the short flag that takes a value (the rest of its group, else the
# next word) and the long ones that take the next word.
# "" for a verb with no value-taking short flag (no one-character flag equals it);
# READ_VERBS is these keys, so a verb read at all has an entry.
VALUE_SHORT = {"clean": "e", "branch": "u", "push": "o", "reset": ""}
READ_VERBS = VALUE_SHORT.keys()
VALUE_LONG = {
    "clean": {"--exclude"},
    "branch": {"--set-upstream-to"},
    "push": {"--repo", "--push-option", "--receive-pack", "--exec"},
    "reset": set(),
}


def run_commands(text):
    """The words of every command `text` runs: `$(...)`, backtick and `-c`
    bodies included."""
    return [words for words, *_ in scan_commands(text)]


def changes_directory(words):
    words = launched(words)
    while words[:1] == ["builtin"]:
        words = launched(words[1:])
    if words[:1] == ["function"]:  # `function f { cd x; }`
        words = launched(words[3:] if words[2:3] == ["{"] else words[2:])
    return bool(words) and words[0] in ("cd", "pushd")


def flags_of(verb, args):
    """(short flag letters, long options, operands) of a git `verb`'s args."""
    short, long, operands, next_is_value = set(), [], [], False
    for i, w in enumerate(args):
        if next_is_value:
            next_is_value = False
        elif w == "--":
            operands += args[i + 1 :]
            break
        elif w.startswith("--"):
            long.append(w.partition("=")[0])
            next_is_value = w in VALUE_LONG[verb]
        elif w.startswith("-") and len(w) > 1:
            for j, c in enumerate(w[1:], 1):
                short.add(c)
                if c == VALUE_SHORT[verb]:
                    next_is_value = j == len(w) - 1
                    break
        else:
            operands.append(w)
    return short, long, operands


def has_long(long, name):
    """Is `name`, or an abbreviation git may take for it, among `long`?"""
    return any(len(o) > 2 and name.startswith(o) for o in long)


def clean_flags(short, long):
    """(forced, dry run) of a `git clean`'s flags."""
    force = "f" in short or has_long(long, "--force")
    dry = "n" in short or has_long(long, "--dry-run")
    return force, dry and not has_long(long, "--no-dry-run")


def is_dry_clean(words):
    """Is `words` a `git clean -f...` that removes nothing? Only the spelling
    the guard's adjacency patterns match: no option between `git` and `clean`."""
    words = launched(words)
    if words[:2] != ["git", "clean"] or not words[2:3] or words[2][:2] != "-f":
        return False
    short, long, _ = flags_of("clean", words[2:])
    return all(clean_flags(short, long))


def blank_other_dash_r(text):
    """`text` with each `-R...` word of an `OTHER_DASH_R` command replaced by
    `-`, so the owner scan does not read what follows as a repo."""
    spans = []
    for words, *_ in commands(tokenize(text, [])):
        rest = launched(words)
        if rest and Path(rest[0]).name in OTHER_DASH_R:
            spans += [w.span for w in rest[1:] if w.startswith("-R")]
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + "-" + text[end:]
    return text


def forced_delete(short, long):
    """Do these `git branch` flags delete a branch whatever its merge state?"""
    delete = "d" in short or has_long(long, "--delete")
    force = "f" in short or has_long(long, "--force")
    return "D" in short or (delete and force)


def branch_deletes(words):
    """(`-C` dirs, branch names) when `words` force-delete branches, else None."""
    call = git_call(words)
    if not call or call[1] != "branch":
        return None
    short, long, operands = flags_of("branch", call[2])
    if not forced_delete(short, long):
        return None
    run = launched(words)
    options = run[1 : len(run) - len(call[2]) - 1]
    return [b for a, b in pairwise(options) if a == "-C"], operands


def destroys(words, skip_branch=False):
    """`clean`, `branch`, `reset` or `push` when `words` run git to destroy
    work or to force a push, else None."""
    call = git_call(words)
    if not call or call[1] not in READ_VERBS or (skip_branch and call[1] == "branch"):
        return None
    _, verb, args = call
    short, long, operands = flags_of(verb, args)
    if verb == "clean":
        force, dry = clean_flags(short, long)
        return verb if force and not dry else None
    if verb == "branch":
        return verb if forced_delete(short, long) else None
    if verb == "reset":
        return verb if has_long(long, "--hard") else None
    lease = any(o.startswith("--force-w") for o in long)
    plus = any(o.startswith("+") for o in operands)
    # `--force` exactly: git calls a shorter `--forc` ambiguous.
    return verb if "f" in short or "--force" in long or (plus and not lease) else None


def handed_commands(text, depth=0):
    """`run_commands`, and each word holding blanks read as a script too: what
    a shell handed the text may run."""
    for words in run_commands(text):
        yield words
        if depth < MAX_DEPTH:
            for w in words:
                if any(c.isspace() for c in w):
                    yield from handed_commands(w, depth + 1)


def main():
    text = sys.stdin.read()
    if sys.argv[1:] == ["drycleans"]:
        print(sum(map(is_dry_clean, run_commands(text))))
        return 0
    if sys.argv[1:] == ["repo-flags"]:
        sys.stdout.write(blank_other_dash_r(text))
        return 0
    if sys.argv[1:] == ["walk"]:
        sys.stdout.write("".join(f"{f}\0" for f in walk(text, changes_directory)))
        return 0
    if sys.argv[1:] == ["cd"]:
        print("cd" if any(map(changes_directory, run_commands(text))) else "none")
        return 0
    if sys.argv[1:2] == ["flags"]:
        read = handed_commands if "--handed" in sys.argv[2:] else run_commands
        skip = "--no-branch" in sys.argv[2:]
        print(next(filter(None, (destroys(w, skip) for w in read(text))), "none"))
        return 0
    if sys.argv[1:] == ["branches"]:
        for words in run_commands(text):
            found = branch_deletes(words)
            if found:
                dirs, names = found
                print(
                    *[f"C{d}" for d in dirs], *[f"N{n}" for n in names], "E", sep="\n"
                )
                if not names:
                    print("Xa forced delete naming no branch")
        print("OK")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
