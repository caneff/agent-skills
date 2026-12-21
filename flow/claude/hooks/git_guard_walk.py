"""The ordered walk behind git-guard-read.py's `walk` mode (#3091): where each
`git push`, `git worktree` and `gh pr create` of a command runs, and the
`-C`/`--repo` values a literal `NAME=...` fixed before it.

A top-level statement that is exactly `cd <literal absolute or ~/ path>` sets
the directory of the statements after it when it runs whatever came before it
(it opens an and-or list, or follows a cd or an assignment), ends with `&&`, `;`
or a newline and names a directory that exists. Every other cd the command
runs (a subshell, an `if` or loop body, after `||` or a pipe, behind `pushd`,
with an expansion or `..`) makes the walk refuse, as does anything it cannot
place. The answer is a list of fields for the caller to cut: `D<dir>`,
`S<statement>` per command and `OK`, or `X<why>` alone. A walk that did not
print `OK` has told nothing."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from footgun_shell import MAX_DEPTH, scan_commands
from footgun_tokenize import REDIRECTS, SEPARATORS, tokenize

CD_ENDS = {"&&", ";", "\n", None}  # what may follow an accepted cd
CD_STARTS = {";", "\n", None}  # what may precede a statement that opens a list
BAD_PATH = re.compile(r'[$`\\*?\[\]{}"\n]')
ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
WRITE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\+?=.*)?", re.S)
PATH_VALUE = re.compile(r"/[\w./@+,:%-]*")
REPO_VALUE = re.compile(r"[\w.-]+(/[\w.-]+){1,2}")
REFERENCE = re.compile(r"\$(\w+)|\$\{(\w+)\}")
SKIP_HEAD = {"then", "do", "else", "elif", "!"}
OPEN, CLOSE = {"if", "for", "while", "until", "{"}, {"fi", "done", "}"}
UNREAD = {"case", "select", "esac", "function", "coproc"}
# Commands that may write any variable, which clears every literal.
WRITERS = {"declare", "typeset", "local", "read", "mapfile", "readarray", "getopts"} | {
    "eval", "source", ".", "unset", "let", "set", "trap",
}  # fmt: skip
FUNCTION = re.compile(r"\(\s*\)|(^|[\s;&|])function\s")
REPO_FLAGS = ("-C", "--repo", "-R")


@dataclass
class Stmt:
    words: list
    depth: int  # parenthesis depth at its start
    before: str | None  # the separator that ended the statement before it
    after: str | None = None  # its own; None at an end


def statements(text):
    """The simple commands of `text` in order, each with the separator that
    ended the one before (`before`) and its own (`after`), `None` at an end,
    and the parenthesis depth it starts at."""
    out, words, skip, depth, started = [], [], False, 0, 0

    def close(sep):
        nonlocal words
        if words:
            st = Stmt(words, started, out[-1].after if out else None)
            st.after = sep
            out.append(st)
        words = []

    for kind, tok in tokenize(text, []):
        if kind == "o" and tok in SEPARATORS:
            close(tok)
            depth += (tok == "(") - (tok == ")")
        elif kind == "o":
            skip = skip or tok in REDIRECTS
        elif skip:
            skip = False
        else:
            started = depth if not words else started
            words.append(tok)
    close(None)
    return out


def interesting(words):
    """Might `words` run a push, a `git worktree` or a `gh pr create`/`new`? Read
    by the words, not by what `launched` unwraps: a wrapper it does not know
    (`setsid git push`) must not make the command one the walk finds nothing in.
    Over-reading only hands the check a command it then passes."""
    names = [Path(w).name for w in words]
    for tool, verbs in (
        ("git", {"push", "worktree"}),
        ("git.exe", {"push", "worktree"}),
    ):
        if tool in names and verbs & set(words[names.index(tool) + 1 :]):
            return True
    if "gh" in names:
        rest = words[names.index("gh") + 1 :]
        return "pr" in rest and bool({"create", "new"} & set(rest))
    return False


def head(words):
    i = 0
    while i < len(words) - 1 and words[i] in SKIP_HEAD:
        i += 1
    return words[i]


def literal_cd(word, text):
    """The absolute directory the word `word` of `text` names, or None when it
    is not a literal that exists. A `~` counts only unquoted."""
    path = str(word)
    if path == "~" or path.startswith("~/"):
        home = os.environ.get("HOME", "")
        if text[word.span[0]] != "~" or not home.startswith("/"):
            return None
        path = (home.rstrip("/") + path[1:]) or "/"
    if not path.startswith("/") or BAD_PATH.search(path) or ".." in path.split("/"):
        return None
    return path if Path(path).is_dir() else None


def slice_of(text, st, swaps):
    """The source of the statement `st`, each (word, value) of `swaps` replaced."""
    lo, hi = st.words[0].span[0], st.words[-1].span[1]
    out = text[lo:hi]
    for word, value in sorted(swaps, key=lambda s: -s[0].span[0]):
        a, b = word.span[0] - lo, word.span[1] - lo
        out = out[:a] + value + out[b:]
    return out


def reference(word):
    """NAME when `word` is exactly `$NAME` or `${NAME}`, else None."""
    m = REFERENCE.fullmatch(word)
    return m and (m[1] or m[2])


def resolved_flags(st, known):
    """[(word, value)] for each `-C`/`--repo`/`-R` value of `st` that is
    `$NAME` or `${NAME}` of a literal in `known`."""
    swaps, words = [], st.words
    for i, w in enumerate(words):
        flag, eq, value = str(w).partition("=")
        if eq and flag == "--repo":  # `--repo=$R`: the value is part of this word
            name = reference(value)
            if name in known:
                swaps.append((w, f"--repo={known[name]}"))
        elif w in REPO_FLAGS and i + 1 < len(words):
            name = reference(words[i + 1])
            if name in known:
                swaps.append((words[i + 1], known[name]))
    return swaps


def place(text, st, here, swaps, depth):
    """[(dir, source)] for the interesting commands of `st` and, read the same
    way, of the `$(...)` and backtick bodies in it."""
    source = slice_of(text, st, swaps)
    out = [(here, source)] if interesting(st.words) else []
    if depth >= MAX_DEPTH:
        return out
    bodies = []
    tokenize(source, bodies)
    for body in bodies:
        for inner in statements(body):
            out += place(body, inner, here, [], depth + 1)
    return out


def walk(text, changes_directory):
    """The fields for `text`, as the module docstring says."""
    records, accepted, known, here = [], 0, {}, ""
    cdepth, unread, prev_safe = 0, False, False
    for st in statements(text):
        words = st.words
        h = head(words)
        top = st.depth == 0 and cdepth == 0 and h == words[0] and h not in OPEN | CLOSE
        if h in OPEN:
            cdepth += 1
        elif h in CLOSE:
            cdepth -= 1
        unread = unread or h in UNREAD or cdepth < 0
        # It runs whatever came before it: it opens an and-or list, or follows
        # a cd or an assignment, which cannot fail.
        unconditional = st.before in CD_STARTS or (st.before == "&&" and prev_safe)
        prev_safe = False
        if (
            top
            and len(words) == 2
            and words[0] == "cd"
            and unconditional
            and st.after in CD_ENDS
            and (target := literal_cd(words[1], text))
        ):
            accepted += 1
            here, prev_safe = target, True
            continue
        assign = top and unconditional and all(ASSIGN.fullmatch(w) for w in words)
        # Anything that may write a variable drops what was known of it, and
        # a function may write one at a call the walk does not follow.
        if h in WRITERS or (h == "printf" and "-v" in words) or FUNCTION.search(text):
            known.clear()
        for w in words:
            m = WRITE.fullmatch(w)
            if m and m[1] in known:
                del known[m[1]]
        if assign:
            prev_safe = True
            for w in words:
                name, value = ASSIGN.fullmatch(w).groups()
                if ".." not in value.split("/") and (
                    PATH_VALUE.fullmatch(value) or REPO_VALUE.fullmatch(value)
                ):
                    known[name] = value
        swaps = resolved_flags(st, known) if top and not assign else []
        records += place(text, st, here, swaps, 0)
    commands = [w for w, *_ in scan_commands(text)]
    found = sum(map(interesting, commands))
    if not found:
        return ["OK"]
    if unread or cdepth:
        return [
            "Xa case, select or function the walk does not read, or an unclosed block"
        ]
    if found != len(records):
        return [
            "Xa command the walk cannot place (handed to a shell, or in a redirect)"
        ]
    if sum(map(changes_directory, commands)) != accepted:
        return [
            "Xa cd that is not a literal top-level `cd <absolute path>` before the command"
        ]
    out = []
    for dir_, source in records:
        out += [f"D{dir_}", f"S{source}"]
    return [*out, "OK"]
