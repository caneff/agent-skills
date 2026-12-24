"""What a source file says, per language, for `tests/suite-edges.py`: its
lines with comments, docstrings and commit messages blanked (`source_lines`), the
language of a file with no extension (`language`), and the modules its Python
imports (`imported_modules`, `shell_imports`). Text in, answers out: it reads no
file and knows nothing of the tree."""

import ast
import io
import re
import tokenize
from pathlib import PurePosixPath

C_LIKE = (".js", ".mjs", ".cjs", ".ts", ".tsx")
INTERPRETERS = {"bash": ".sh", "sh": ".sh", "python": ".py", "node": ".js"}
SHEBANG = re.compile(r"#!.*[/ ](bash|sh|python|node)[\d.]*(?:\s|$)")
NAME = r"[\w.]+(?:[ ]+as[ ]+\w+)?"
SHELL_IMPORT = re.compile(
    rf"\b(?:from[ ]+([\w.]+)[ ]+)?import[ ]+({NAME}(?:[ ]*,[ ]*{NAME})*)"
)
COMMIT_LINE = re.compile(
    r"\bcommit\b.*\s[\"']?-\w*m\b"
)  # a `git commit -m` line: its message is prose


def language(path, text):
    """The suffix that names what `path` is written in: its own, or for a file
    with none, its `#!` line's (`` when that names no language read here)."""
    suffix = PurePosixPath(path).suffix
    if suffix:
        return suffix
    ran = SHEBANG.match(text)
    return INTERPRETERS[ran[1]] if ran else ""


def _strip_line_comment(line, markers):
    """Cut a `#` or `//` comment that is not inside a quoted string."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif any(line.startswith(m, i) for m in markers):
            before = line[i - 1] if i else " "
            if line.startswith("//", i) and before == ":":  # a URL scheme
                i += 1
                continue
            if line.startswith("#", i) and not before.isspace():
                i += 1
                continue
            return line[:i]
        i += 1
    return line


def _python_lines(text):
    lines = text.splitlines()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                row, col = tok.start
                lines[row - 1] = lines[row - 1][:col]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # a file that will not tokenise keeps its comments: more edges, never fewer
    try:
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                for n in range(node.lineno - 1, node.end_lineno):
                    lines[n] = ""
    except SyntaxError:
        pass
    return lines


def _c_like_lines(text):
    out, in_block = [], False
    for raw in text.splitlines():
        line = raw
        if in_block:
            if "*/" not in line:
                out.append("")
                continue
            line = line.split("*/", 1)[1]
            in_block = False
        if "/*" in line and "*/" not in line.split("/*", 1)[1]:
            line, in_block = line.split("/*", 1)[0], True
        out.append(_strip_line_comment(line, ("//",)))
    return out


def source_lines(path, text):
    """The lines of `text` that are code: a comment, a docstring and a line that
    commits with `-m` are blanked, keeping every line number."""
    kind = language(path, text)
    if kind == ".py":
        lines = _python_lines(text)
    elif kind == ".sh":
        lines = [_strip_line_comment(l, ("#",)) for l in text.splitlines()]
    else:
        lines = _c_like_lines(text)
    return ["" if COMMIT_LINE.search(l) else l for l in lines]


def _dotted(module, names=()):
    """`a.b` and what is imported from it as every dotted name a file could hold:
    `a`, `a.b`, `a.b.<name>`."""
    parts = module.split(".")
    found = {".".join(parts[: i + 1]) for i in range(len(parts))}
    return found | {f"{module}.{name}" for name in names}


def imported_modules(text):
    names = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                names |= _dotted(a.name)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            names |= _dotted(n.module, [a.name for a in n.names])
        elif (
            isinstance(n, ast.Call)
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
        ):
            f = n.func
            if (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")) in (
                "import_module",
                "__import__",
            ):
                names |= _dotted(n.args[0].value)
    return names


def shell_imports(code):
    """What the Python written inside a shell file imports."""
    names = set()
    for package, listed in SHELL_IMPORT.findall(code):
        imported = [name.split()[0] for name in listed.split(",")]
        for module in [package] if package else imported:
            names |= _dotted(module, imported if package else ())
    return names
