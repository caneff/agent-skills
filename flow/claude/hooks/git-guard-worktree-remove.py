#!/usr/bin/env python3
"""The forced `git worktree remove` calls in a command, for
git-guard-destroyers-lib.sh (#2491). Reads the command on stdin; quoted text
and heredoc bodies are data, as footgun_tokenize.py reads them.

Writes NUL-ended fields: per forced removal `C<dir>` for each `git -C`, `T<path>`
for each target, `X<why>` when the target cannot be told, then `E`. A last `OK`
says the scan finished, so a scan that did not run is never "no removal".
"""

import sys
from itertools import pairwise
from pathlib import Path

# The hook runs from another directory, maybe under `python3 -I`.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from footgun_hook_bypass import git_call
from footgun_shell import launched, strip_heredocs
from footgun_tokenize import commands, tokenize


def forced(args):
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


def removal_args(verb, args):
    """(args after `worktree remove`, why the call cannot be told) when
    `git <verb> <args>` is, or through an expansion may be, a removal."""
    if verb == "worktree" and args[:1] == ["remove"]:
        return args[1:], None
    expanded_sub = verb == "worktree" and args and "$" in args[0]
    expanded_verb = "$" in verb and args[:1] == ["remove"]
    if expanded_sub or expanded_verb:
        return args[1:], "a subcommand the shell expands"
    return None


def runs(words):
    """(command words, why its target cannot be told): `words` itself, and
    each command a `find -exec` in it runs."""
    yield words, None
    run = launched(words)
    if run and Path(run[0]).name == "find":
        for i, word in enumerate(run):
            if word in ("-exec", "-execdir", "-ok", "-okdir"):
                yield run[i + 1 :], "find runs it"


def removals(command):
    nested = []
    tokens = tokenize(strip_heredocs(command), nested)
    for simple, _, _ in commands(tokens):
        for words, why in runs(simple):
            call = git_call(words)
            found = call and removal_args(call[1], call[2])
            if not found:
                continue
            args, expanded = found
            targets = forced(args)
            if targets is None:
                continue
            run = launched(words)
            prefix = words[: max(len(words) - len(run), 0)]
            git_options = run[1 : len(run) - len(call[2]) - 1]
            dirs = [b for a, b in pairwise(git_options) if a == "-C"]
            # `env -C` and `sudo -D` move git where this scan does not follow.
            if any(w.startswith(("-C", "-D", "--chdir")) for w in prefix):
                why = why or "a prefix that changes directory"
            if any(Path(w).name == "xargs" for w in prefix):
                why = why or "xargs adds the targets: it is handed to a shell"
            yield dirs, targets, why or expanded


def main():
    out = []
    for dirs, targets, why in removals(sys.stdin.read()):
        out += [f"C{d}" for d in dirs] + [f"T{t}" for t in targets]
        out += ([f"X{why}"] if why else []) + ["E"]
    sys.stdout.write("".join(f"{field}\0" for field in [*out, "OK"]))


if __name__ == "__main__":
    main()
