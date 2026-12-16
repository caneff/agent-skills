"""Reads the command on stdin for block-dangerous-git.sh by its words, with
footgun_tokenize.py, so quoted text, comments and heredoc bodies are data.
Prints one answer line; the guard treats anything but the clean answer,
a crash included, as a hit.

  cd    `cd` when the shell runs a cd or pushd, else `none`
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from footgun_shell import launched, scan_commands  # noqa: E402


def run_commands(text):
    """The words of every command `text` runs: `$(...)`, backtick and `-c`
    bodies included."""
    ticks = []
    found = [words for words, *_ in scan_commands(text, ticks=ticks)]
    # A backtick body inside double quotes reaches only `ticks`.
    done = 0
    while done < len(ticks):
        body, done = ticks[done], done + 1
        found += [words for words, *_ in scan_commands(body, ticks=ticks)]
    return found


def changes_directory(words):
    words = launched(words)
    while words and words[0] in ("builtin", "coproc"):
        words = launched(words[1:])
    if words[:1] == ["function"]:  # `function f { cd x; }`
        words = launched(words[3:] if words[2:3] == ["{"] else words[2:])
    return bool(words) and words[0] in ("cd", "pushd")


def main():
    text = sys.stdin.read()
    if sys.argv[1:] == ["cd"]:
        print("cd" if any(map(changes_directory, run_commands(text))) else "none")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
