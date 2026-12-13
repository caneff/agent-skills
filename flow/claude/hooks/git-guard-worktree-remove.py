#!/usr/bin/env python3
"""The forced `git worktree remove` calls in a command, for
git-guard-destroyers-lib.sh (#2491). Reads the command on stdin; quoted text
and heredoc bodies are data, as block-footguns.py's tokenizer reads them.

Writes NUL-ended fields: per forced removal `C<dir>` for each `git -C`, `T<path>`
for each target, `X` when a prefix changes directory, then `E`. A last `OK`
says the scan finished, so a scan that did not run is never "no removal".
"""

import importlib.util
import sys
from itertools import pairwise
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "footguns", Path(__file__).resolve().with_name("block-footguns.py")
)
footguns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(footguns)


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


def removals(command):
    nested = []
    tokens = footguns.tokenize(footguns.strip_heredocs(command), nested)
    for words, _, _ in footguns.commands(tokens):
        call = footguns.git_call(words)
        if not call or call[1] != "worktree" or call[2][:1] != ["remove"]:
            continue
        targets = forced(call[2][1:])
        if targets is None:
            continue
        run = footguns.launched(words)
        prefix = words[: max(len(words) - len(run), 0)]
        git_options = run[1 : len(run) - len(call[2]) - 1]
        dirs = [b for a, b in pairwise(git_options) if a == "-C"]
        # `env -C` and `sudo -D` move git where this scan does not follow.
        moved = any(w.startswith(("-C", "-D", "--chdir")) for w in prefix)
        yield dirs, targets, moved


def main():
    out = []
    for dirs, targets, moved in removals(sys.stdin.read()):
        out += [f"C{d}" for d in dirs] + [f"T{t}" for t in targets]
        out += ["X"] * moved + ["E"]
    sys.stdout.write("".join(f"{field}\0" for field in [*out, "OK"]))


if __name__ == "__main__":
    main()
