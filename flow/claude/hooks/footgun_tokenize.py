"""The shell tokenizer block-footguns.py reads commands with: words and
operators, quotes, comments, `$(...)` and backtick bodies, and the split into
simple commands. A reader for the guards, not a full shell parser."""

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


def ansi_end(s, start):
    """The index of the `'` closing a `$'...'` whose body starts at `start`,
    or len(s) when it never closes. A backslash escapes the next character,
    so `$'it\\'s'` holds `it's`."""
    i, n = start, len(s)
    while i < n and s[i] != "'":
        i += 2 if s[i] == "\\" else 1
    return min(i, n)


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
        if c == "$" and s[i + 1 : i + 2] == "'":
            j = ansi_end(s, i + 2)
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
        elif c == "$" and s[i + 1 : i + 2] == "'":
            j = ansi_end(s, i + 2)
            body, k, text = s[i + 2 : j], 0, ""
            while k < len(body):
                if body[k] == "\\" and k + 1 < len(body):
                    k += 1
                    text += ANSI_ESCAPES.get(body[k], body[k])
                else:
                    text += body[k]
                k += 1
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
                skip = True  # the next word is the redirect's target
                stdin = stdin or text in STDIN_OPS
            continue
        if skip:
            skip = False
            continue
        words.append(text)
    yield from done()
