"""Guard 2 of block-footguns.py (truncate-then-read `open()`). Its rules are
in that docstring."""

import re

OPEN_ARG = r"(?P<arg>[^,()]*(?:\([^()]*\)[^,()]*)*?)"
OPEN_CALL = re.compile(r"\bopen\(\s*" + OPEN_ARG + r"\s*[,)]")
WRITE_OPEN = re.compile(
    r"""\bopen\(\s*"""
    + OPEN_ARG
    + r"""\s*,\s*(?:mode\s*=\s*)?['"](?P<mode>[^'"]*)['"]"""
)
MODE_LITERAL = re.compile(r"""['"]([rwaxbt+U]+)['"]""")


def norm(arg):
    return re.sub(r"""\s+|['"]""", "", arg)


def statement_tail(text, start):
    """Text from `start` to the end of its statement: a top-level `;` or a
    newline outside brackets. A header ending in `:` (a `with`) takes the
    lines indented deeper than the header's line."""
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif c == ";" and depth == 0:
            return text[start:i]
        elif c == "\n" and depth == 0:
            break
        i += 1
    head = text[start:i]
    if not head.rstrip().endswith(":"):
        return head
    line_start = text.rfind("\n", 0, start) + 1
    indent = len(text[line_start:]) - len(text[line_start:].lstrip(" \t"))
    body = [head]
    for line in text[i + 1 :].split("\n"):
        if line.strip() and len(line) - len(line.lstrip(" \t")) <= indent:
            break
        body.append(line)
    return "\n".join(body)


def reads_after_truncate(command):
    """Not a predicate: the path expression (a string) a `command` opens for writing with
    `open(p, "w")` and then opens again for reading in the same statement, or None. The
    truncating open has emptied the file by then."""
    if "open(" not in command:
        return None
    # `python3 -c "open(p,\"w\")"`: the shell's quoting layer is not python's.
    text = command.replace('\\"', '"').replace("\\'", "'")
    for m in WRITE_OPEN.finditer(text):
        if "w" not in m.group("mode"):
            continue
        arg = norm(m.group("arg"))
        if not arg:
            continue
        tail = statement_tail(text, m.end())
        for r in OPEN_CALL.finditer(tail):
            if norm(r.group("arg")) != arg:
                continue
            call_end = tail.find(")", r.start())
            call = tail[r.start() : call_end + 1 if call_end >= 0 else None]
            mode = MODE_LITERAL.search(call)
            if mode and re.search(r"[wax]", mode.group(1)):
                continue
            return m.group("arg").strip()
    return None
