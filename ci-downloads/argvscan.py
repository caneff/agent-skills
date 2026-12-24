"""The argument-list half of ci-downloads' checker: a download in a test file
is an argument list (`execFileSync('uv', ['run', '--with', 'pillow'])`,
`subprocess.run(["uv", "run", ...])`), not a shell line. Each list is
rebuilt as a shell command so shellscan reads it as it reads a gate."""

import re
import shlex

from shellscan import ARGV_PROGRAMS

CODE_SUFFIXES = {".mjs", ".cjs", ".js", ".mts", ".cts", ".ts", ".py"}
PLACEHOLDER = "__ARG__"
_LITERAL = r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`"""
# A call's program as a string, then its argument array: `execFileSync('uv', [`.
_CALL = re.compile(rf"({_LITERAL})\s*,\s*\[")
_ARRAY = re.compile(rf"\[\s*(?={_LITERAL})")
_PAIRS = {"[": "]", "(": ")", "{": "}"}


def _literal(element):
    """The string an element is, or None for a variable, a call, a spread or a
    template with `${`."""
    element = re.sub(r"(?m)^\s*(?://|#).*$", "", element).strip()
    if re.fullmatch(_LITERAL, element) and not (element[0] == "`" and "${" in element):
        return element[1:-1]
    return None


def _elements(text, start):
    """`(elements, end)` of the array literal whose `[` is at `start`; None when
    it never closes."""
    depth, quote, begin, found = 0, None, start + 1, []
    i = start
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c == "#" or text.startswith("//", i):
            i = text.find("\n", i)
            if i < 0:
                return None
        elif c in _PAIRS:
            depth += 1
        elif c in "]})":
            depth -= 1
            if depth == 0:
                found.append(text[begin:i])
                return [e for e in found if e.strip()], i
        elif c == "," and depth == 1:
            found.append(text[begin:i])
            begin = i + 1
        i += 1
    return None


def _script(words):
    return " ".join(shlex.quote(w) if w != PLACEHOLDER else w for w in words)


_CONSTANT = re.compile(r"(?:\b(?:const|let|var)\s+)?(\w+)\s*=\s*\[")


def _constants(text):
    """`{name: [element, ...]}` for each `NAME = [...]` array literal in `text`:
    a shared base of arguments (`...BASE_ARGS`) is spelled out where it is used."""
    return {
        m.group(1): parsed[0]
        for m in _CONSTANT.finditer(text)
        if (parsed := _elements(text, m.end() - 1))
    }


def _spread(elements, constants, depth=0):
    """`elements` with each `...NAME` (JavaScript) or `*NAME` (Python) of a
    constant array of this file replaced by that array's elements."""
    out = []
    for element in elements:
        m = re.fullmatch(r"\s*(?:\.\.\.|\*)(\w+)\s*", element)
        if m and m.group(1) in constants and depth < 4:
            out.extend(_spread(constants[m.group(1)], constants, depth + 1))
        else:
            out.append(element)
    return out


def commands(text):
    """`(1-based line, shell script)` for each argument list in `text` that is
    a program name and its arguments."""
    constants = _constants(text)
    found = {}
    for call in _CALL.finditer(text):
        name = _literal(call.group(1))
        parsed = _elements(text, call.end() - 1)
        if name is not None and parsed:
            found[call.start()] = [call.group(1), *_spread(parsed[0], constants)]
    for array in _ARRAY.finditer(text):
        parsed = _elements(text, array.start())
        first = _literal(parsed[0][0]) if parsed else None
        if first is not None and first.rsplit("/", 1)[-1] in ARGV_PROGRAMS:
            found.setdefault(array.start(), _spread(parsed[0], constants))
    for pos, elements in sorted(found.items()):
        words = [_literal(e) for e in elements]
        words = [PLACEHOLDER if w is None else w for w in words]
        yield text.count("\n", 0, pos) + 1, _script(words)
