"""Which changed files changed in nothing but comments, for
`tests/suite-edges.py --select --base`: those select no suite.

By whole line, and failing safe: a line is a comment only when it is proven one.
A line of code with a trailing comment is code, and so are a blank line, a
docstring, a comment a tool obeys (`DIRECTIVE`, and moving one across a line its
reader stops at), a line that only looks like a comment (a `#` line in a
here-document or a string), and every line of a file whose language is not read
here. A file added, deleted or given another mode changed in more than comments.

`edge_sources.source_lines` also drops comments, and must not be used for this: it
cuts trailing ones and guesses where it cannot parse, which there costs a spare
edge and here would skip a suite."""

import difflib
import io
import os
import re
import subprocess
import tokenize

from edge_sources import C_LIKE, language

DIRECTIVE = re.compile(
    r"\s*(?:#!|///|//!|(?:#|//|/\*+)\s*(?:all\.sh:|shellcheck\b|ruff:|fmt:|type:|mypy:"
    r"|pyright:|noqa|pragma|coding|-\*-|@|eslint|prettier|biome))"
)
# What opens a string that can run over lines, per language. A Python or shell
# file is read by its own parser instead.
# `.tsx` is left out: text between its tags can start with `//`.
MULTILINE = {
    **dict.fromkeys(C_LIKE[:-1], ("`",)),
    ".rs": ('"',),
    ".toml": ('"""', "'''"),
}
DOUBLE = r"\"(?:[^\"\\]|\\.)*\""
PAIRED_JS = re.compile(rf"{DOUBLE}|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`")
PAIRED_RUST = re.compile(DOUBLE)
# The first lines a tool reads for a directive: `#!` on 1, `coding` on 1-2, and
# `# all.sh:` on 1-20 (`tests/all.sh`).
HEADS = (1, 2, 20)
# Two of these in a row are a syntax error wherever bash is reading commands,
# and mean nothing inside a string or a here-document.
NOT_SHELL = ";; ;;"


def _python(lines):
    text = "\n".join(lines)
    if re.search(r"^# /// \w", text, re.M):  # inline script metadata: uv reads it
        return set()
    found = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            row, col = tok.start
            if tok.type == tokenize.COMMENT and not lines[row - 1][:col].strip():
                found.add(row - 1)
    except (tokenize.TokenError, SyntaxError, IndexError):
        return set()
    return found


def _parses(lines):
    ran = subprocess.run(
        ["bash", "-n"],
        input="\n".join(lines).encode(),
        capture_output=True,
        env={**os.environ, "BASH_ENV": ""},
    )
    return ran.returncode == 0


def _shell(lines, asked):
    """The lines of `asked` bash itself skips: `#` lines where a syntax error in
    their place is one."""
    marked = {i for i in asked if lines[i].lstrip().startswith("#")}
    if not marked or not _parses(lines):
        return set()
    return {
        i
        for i in marked
        if not (i and lines[i - 1].endswith("\\"))
        and not _parses([*lines[:i], NOT_SHELL, *lines[i + 1 :]])
    }


def _closes_what_it_opens(line, kind):
    """Every string opened on this line ends on it, as far as pairing quotes can
    tell. What could fool the pairing is no answer: a raw string or a quoted quote
    in Rust, `${` or a `/` (a regular expression may hold a quote) in JavaScript."""
    if kind == ".toml":
        return False
    if kind == ".rs":
        odd = re.search(r"\br#*\"|'\\?\"'", line)
        return not odd and '"' not in PAIRED_RUST.sub("", line)
    left = PAIRED_JS.sub("", line)
    return "${" not in line and not any(c in left for c in "\"'`/")


def _marked(lines, kind):
    """Comment lines of a language with no parser at hand, read top down. From a
    line that may open a string or a block comment running on, nothing is proven
    until the last line that could close it."""
    openers = MULTILINE[kind]
    blocks = kind != ".toml"
    closers = (*openers, "*/") if blocks else openers
    last = max(
        (i for i, l in enumerate(lines) if any(c in l for c in closers)), default=-1
    )
    found, in_block, unsure = set(), False, False
    for i, line in enumerate(lines):
        text = line.strip()
        if unsure and i <= last:
            continue
        unsure = False
        if not in_block and i and lines[i - 1].endswith("\\"):
            pass  # a string may run on through the backslash
        elif not in_block and text.startswith("//" if blocks else "#"):
            found.add(i)
            continue
        elif in_block or (blocks and text.startswith("/*")):
            _, closed, after = (text if in_block else text[2:]).partition("*/")
            in_block = not closed
            if not after:
                found.add(i)
                continue
        opens = blocks and "/*" in line
        if opens or (
            any(o in line for o in openers) and not _closes_what_it_opens(line, kind)
        ):
            unsure = True
    return found


def _code(lines, kind, changed):
    """`lines` without the ones proven comments; a directive comes with the
    `HEADS` it stands in."""
    if kind == ".py":
        found = _python(lines)
    elif kind == ".sh":
        found = _shell(lines, changed)
    else:
        found = _marked(lines, kind)
    code = []
    for i, line in enumerate(lines):
        if DIRECTIVE.match(line):
            code.append((line, [n for n in HEADS if i < n]))
        elif i not in found:
            code.append(line)
    return code


def same_code(path, old, new):
    """Whether two versions of `path` differ, and only in comment lines."""
    kind = language(path, new)
    if old == new or kind != language(path, old):
        return False
    if kind not in (".py", ".sh", *MULTILINE):
        return False
    before, after = old.split("\n"), new.split("\n")
    gone, come = set(), set()
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            gone.update(range(i1, i2))
            come.update(range(j1, j2))
    return _code(before, kind, gone) == _code(after, kind, come)


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def comment_only(base, paths):
    """The `paths` whose change in `<base>...HEAD` is comment lines alone. Git
    failing raises `CalledProcessError`: no answer, never "code"."""
    raw = _git("diff", "--raw", "-z", "--no-abbrev", "--no-renames", f"{base}...HEAD")
    fields = raw.decode("utf-8", "surrogateescape").split("\0")
    found = set()
    for meta, path in zip(fields[::2], fields[1::2], strict=False):
        old_mode, new_mode, old, new, status = meta.lstrip(":").split()
        if (
            path not in paths
            or status != "M"
            or old_mode != new_mode
            or old_mode[:2] != "10"
        ):
            continue
        try:
            texts = [_git("cat-file", "blob", sha).decode() for sha in (old, new)]
        except UnicodeDecodeError:
            continue
        if same_code(path, *texts):
            found.add(path)
    return found
