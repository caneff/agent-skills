"""The shell tokenizer block-footguns.py reads commands with. A reader for the
guards, not a full shell parser."""

import re

# Longest first, so `<<<` is not read as `<<` then `<`.
OPERATORS = (
    "<<<",
    "<<-",
    "&&",
    "||",
    "|&",
    ";;",
    "<<",
    ">>",
    ">&",
    "&>",
    "<&",
    "|",
    ";",
    "&",
    "(",
    ")",
    "<",
    ">",
)
SEPARATORS = {"&&", "||", "|&", "|", ";", ";;", "&", "(", ")", "\n"}
PIPES = {"|", "|&"}
STDIN_OPS = {"<", "<<", "<<-", "<<<", "<&"}
REDIRECTS = STDIN_OPS | {">", ">>", ">&", "&>"}


ANSI_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b"}
ANSI_NUMBER = re.compile(
    r"x[0-9a-fA-F]{1,2}|[0-7]{1,3}|u[0-9a-fA-F]{1,4}|U[0-9a-fA-F]{1,8}"
)


def ansi_read(s, start):
    """(end, text) of a `$'...'` whose body starts at `start`: `end` is the
    index of the closing `'` (len(s) when it never closes) and `text` the body
    with bash's escapes read, so `$'it\\'s'` holds `it's` and `$'\\x67it'`
    holds `git`."""
    i, n, text = start, len(s), ""
    while i < n and s[i] != "'":
        if s[i] != "\\" or i + 1 >= n:
            text += s[i]
            i += 1
            continue
        m = ANSI_NUMBER.match(s, i + 1)
        if m:
            code = m.group()
            base = 8 if code[0] in "01234567" else 16
            text += chr(int(code if base == 8 else code[1:], base) % 0x110000)
            i = m.end()
            continue
        text += ANSI_ESCAPES.get(s[i + 1], s[i + 1])
        i += 2
    return min(i, n), text


def literal_dollars(s, i):
    """How many `$` of the run at `i` are `$$` (the pid) and so cannot open a
    `$'...'` or `$(...)`: a quote after `$$` is an ordinary quote. The last
    `$` of a run is left for what follows it when that is `(`, or `'` after
    an odd run."""
    run = 1
    while s[i + run : i + run + 1] == "$":
        run += 1
    after = s[i + run : i + run + 1]
    return run - 1 if after == "(" or (after == "'" and run % 2) else run


def close_paren(s, start):
    """The index of the `)` closing a `$(` whose body starts at `start`, or
    len(s) when it never closes. A paren in quotes or after a backslash is
    text, so `$(printf '(')` closes at its own `)`."""
    depth, i, n = 1, start, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "$" and literal_dollars(s, i):
            i += literal_dollars(s, i)
            continue
        if c == "$" and s[i + 1 : i + 2] == "'":
            j = ansi_read(s, i + 2)[0]
            if j >= n:
                return n
            i = j + 1
            continue
        if c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                return n
            i = j + 1
            continue
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            if j >= n:
                return n
            i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


class Word(str):
    """A word token, with the (start, end) of its source text in `span`."""


def tokenize(s, nested, ticks=None):
    """[(kind, text)], kind 'w' (a word, quotes removed) or 'o' (an operator;
    a newline outside quotes is the operator '\\n'). A `$(...)` or backtick
    body is part of the word it sits in (`rg x $(git ls-files)` names a path)
    and is appended to `nested` as text to scan as commands of its own, a
    backtick body inside double quotes too; a backtick body is also appended
    to `ticks`, when given. `$'...'` is one word, its escapes read."""
    out, cur, n, i, start = [], None, len(s), 0, 0

    def flush():
        nonlocal cur
        if cur is not None:
            word = Word(cur)
            word.span = (start, min(i, n))
            out.append(("w", word))
            cur = None

    while i < n:
        c = s[i]
        if cur is None:
            start = i
        if c in " \t\r":
            flush()
        elif c == "\n":
            flush()
            out.append(("o", "\n"))
        elif c == "#" and cur is None:
            while i < n and s[i] != "\n":
                i += 1
            continue
        elif c == "\\":
            if i + 1 < n and s[i + 1] != "\n":
                cur = (cur or "") + s[i + 1]
            i += 2
            continue
        elif c == "$" and literal_dollars(s, i):
            k = literal_dollars(s, i)
            cur = (cur or "") + "$" * k
            i += k
            continue
        elif c == "$" and s[i + 1 : i + 2] == "'":
            j, text = ansi_read(s, i + 2)
            cur = (cur or "") + text
            i = j + 1
            continue
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            cur = (cur or "") + s[i + 1 : j]
            i = j + 1
            continue
        elif c == '"':
            j, buf = i + 1, ""
            while j < n and s[j] != '"':
                if s[j] == "\\" and s[j + 1 : j + 2] == "\n":
                    j += 2  # bash removes a backslash-newline inside double quotes
                    continue
                if s[j] == "\\" and j + 1 < n:
                    j += 1
                elif s[j] == "$" and s[j + 1 : j + 2] == "(":
                    # A `$(...)` body is a script of its own, where quotes count
                    # again: `"$(printf 'a `x` b')"` holds no substitution.
                    end = close_paren(s, j + 2)
                    if end >= n:
                        # Never closed: read on as plain double-quoted text,
                        # so the string still ends at its own `"`.
                        buf += s[j]
                        j += 1
                        continue
                    nested.append(s[j + 2 : end])
                    buf += "$x"
                    j = end + 1
                    continue
                elif s[j] == "`":
                    end = s.find("`", j + 1)
                    end = n if end < 0 else end
                    nested.append(s[j + 1 : end])
                    if ticks is not None:
                        ticks.append(s[j + 1 : end])
                    buf += s[j : end + 1]
                    j = end + 1
                    continue
                buf += s[j]
                j += 1
            cur = (cur or "") + buf
            i = j + 1
            continue
        elif c == "`" or (c == "$" and s[i + 1 : i + 2] == "("):
            body_start = i + (1 if c == "`" else 2)
            if c == "`":
                end = s.find("`", body_start)
                end = n if end < 0 else end
            else:
                end = close_paren(s, body_start)
            nested.append(s[body_start:end])
            if c == "`" and ticks is not None:
                ticks.append(s[body_start:end])
            cur = (cur or "") + "$x"
            i = end + 1
            continue
        else:
            op = next((o for o in OPERATORS if s.startswith(o, i)), None)
            if op:
                # `2>&1`: the digits are a file descriptor, not an operand.
                if cur is not None and cur.isdigit() and op[0] in "<>":
                    cur = None
                flush()
                out.append(("o", op))
                i += len(op)
                continue
            cur = (cur or "") + c
        i += 1
    flush()
    return out


def commands(tokens):
    """Yield (words, piped_in, stdin_supplied) per simple command."""
    words, piped, stdin, prev_pipe, skip = [], False, False, False, False

    def done():
        nonlocal words, piped, stdin, skip
        if words:
            yield (words, piped, stdin)
        words, piped, stdin, skip = [], False, False, False

    for kind, text in tokens:
        if kind == "o" and text in SEPARATORS:
            yield from done()
            prev_pipe = text in PIPES
            continue
        if not words and not stdin:
            piped = prev_pipe
        if kind == "o":
            if text in REDIRECTS:
                skip = True
                stdin = stdin or text in STDIN_OPS
            continue
        if skip:
            skip = False
            continue
        words.append(text)
    yield from done()
