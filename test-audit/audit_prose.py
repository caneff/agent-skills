"""The prose-assertion detector of test-audit's pass one: whether a test's only
assertions check that a prose file (Markdown, a SKILL.md) contains a string."""

import ast
import re

from audit_smells import assertion_mechanisms, call_name, name_of

PROSE_FILE = re.compile(r"\.md\b")
# A call outside this set might run code under test, so the test is not a pure
# prose assertion. The set is file reads and string handling only; anything
# else (a subprocess, an imported function) keeps the test out of the category
# and leaves it to the judgment pass.
PROSE_OK_BUILTINS = frozenset(
    {"Path", "open", "str", "len", "sorted", "set", "list", "any", "all"}
)
# Methods on any receiver: file reads and string handling.
PROSE_OK_METHODS = frozenset(
    {
        "read",
        "read_text",
        "read_bytes",
        "lower",
        "upper",
        "strip",
        "lstrip",
        "rstrip",
        "split",
        "splitlines",
        "replace",
        "startswith",
        "endswith",
        "find",
        "index",
        "count",
        "decode",
        "group",
    }
)
# Methods whose names are generic enough to belong to code under test, so they
# count only on the stdlib module that owns them.
PROSE_OK_MODULE_METHODS = {
    "re": frozenset(
        {"search", "match", "fullmatch", "findall", "sub", "compile", "escape"}
    ),
    "path": frozenset({"join", "dirname", "abspath", "exists"}),
}
# Shell commands that only read or reshape text: the shell counterpart of the
# PROSE_OK_* sets above.
SHELL_OK_WORDS = frozenset(
    {
        "grep",
        "egrep",
        "fgrep",
        "sed",
        "tr",
        "cat",
        "awk",
        "test",
        "[",
        "[[",
        "echo",
        "printf",
        "cd",
        "dirname",
        "pwd",
        "set",
        "case",
        "esac",
        "for",
        "do",
        "done",
        "if",
        "then",
        "else",
        "elif",
        "fi",
        "while",
        "read",
        "local",
        "return",
        "exit",
        "shift",
        "true",
        "false",
        ":",
        "head",
        "tail",
        "wc",
        "sort",
        "cut",
        "uniq",
        "basename",
        "readlink",
        "unset",
        "export",
        "declare",
        "!",
        "{",
        "}",
        ";;",
        "((",
    }
)


def _is_containment_assert(node):
    """True for `assert x in y`, `assert x not in y`, `assert not x in y`, and
    a bare `assert re.search(...)` / `assert not re.search(...)`."""
    test = node.test
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test = test.operand
    if isinstance(test, ast.Compare):
        return all(isinstance(op, (ast.In, ast.NotIn)) for op in test.ops)
    return call_name(test) in {"search", "match", "fullmatch", "findall"}


def _is_prose_call(call, helpers=frozenset()):
    """A file read or string handling, not a call into code under test."""
    f = call.func
    if isinstance(f, ast.Name):
        return f.id in PROSE_OK_BUILTINS or f.id in helpers
    if isinstance(f, ast.Attribute):
        if f.attr in PROSE_OK_METHODS:
            return True
        if (
            f.attr == "join"
            and isinstance(f.value, ast.Constant)
            and isinstance(f.value.value, str)
        ):
            return True
        # Path operations, only on a path built in place: `Path(x).resolve()`.
        if f.attr in {"resolve", "exists", "is_file", "joinpath"} and isinstance(
            f.value, (ast.Call, ast.BinOp)
        ):
            return True
        owner = name_of(f.value)
        return f.attr in PROSE_OK_MODULE_METHODS.get(owner, ())
    return False


def prose_names(tree):
    """Module-level names bound from an expression that spells a `.md` path."""
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            consts = [
                n.value
                for n in ast.walk(node.value)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            ]
            if any(PROSE_FILE.search(c) for c in consts):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


FILE_READS = frozenset({"open", "read", "read_text", "read_bytes"})


def _call_names(func):
    return [name_of(n.func) for n in ast.walk(func) if isinstance(n, ast.Call)]


def _touches_prose(func, prose_names, touching):
    """The function names a prose file, or calls a helper that does. A `.md`
    string alone is not a read: `assert "GLOSSARY.md" in module.CONSTANT`
    spells the name as a needle and reads no file."""
    reads = any(name in FILE_READS for name in _call_names(func))
    for n in ast.walk(func):
        if isinstance(n, ast.Name) and (n.id in prose_names or n.id in touching):
            return True
        if (
            reads
            and isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and PROSE_FILE.search(n.value)
        ):
            return True
    return False


def prose_helpers(tree, prose_names):
    """`(pure, touching)`: names of module-level helper functions (not tests)
    that call nothing but file reads, string handling and each other (pure),
    and of those, the ones that also name a prose file (touching). A test that
    goes through `section("The merge")` is judged like one that reads the file
    itself. Found by fixpoint, since a helper may call another."""
    funcs = {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not n.name.startswith("test_")
    }
    pure, touching = set(), set()
    grew = True
    while grew:
        grew = False
        for name, fn in funcs.items():
            if name not in pure and all(
                _is_prose_call(c, pure) for c in ast.walk(fn) if isinstance(c, ast.Call)
            ):
                pure.add(name)
                grew = True
            if (
                name in pure
                and name not in touching
                and _touches_prose(fn, prose_names, touching)
            ):
                touching.add(name)
                grew = True
    return pure, touching


def is_prose_assertion(
    func, prose_names=frozenset(), helpers=(frozenset(), frozenset())
):
    """6. prose-assertion (Python) — every assertion is a containment check,
    the test reads a prose file (itself, or through a helper of the same
    module that only reads and handles text), and it calls nothing but file
    reads, string handling and such helpers."""
    mechs = assertion_mechanisms(func)
    if not mechs or not all(
        isinstance(m, ast.Assert) and _is_containment_assert(m) for m in mechs
    ):
        return False
    pure, touching = helpers
    if not _touches_prose(func, prose_names, touching):
        return False
    return all(
        _is_prose_call(n, pure) for n in ast.walk(func) if isinstance(n, ast.Call)
    )


def _shell_command_words(source):
    """The first word of every command in a shell script, comments dropped.
    Quoted text and `${...}` expansions are blanked first, except a quoted
    string holding a `$(` command substitution. A word the blanking misses
    can only make the script look more like code, never less."""
    words = []
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # A `${...}` holding a command substitution is code, so it stays.
        line = re.sub(r"\$\{[^}$`]*\}", "", line)
        line = re.sub(r"'[^']*'", "''", line)

        # A quoted string is blanked unless it holds a command substitution. One
        # in command position is the command itself (`"$here/run.sh"`), so it
        # becomes a word no text command matches.
        def _blank(m, line=line):
            before = line[: m.start()].rstrip()
            at_command = not before or before.endswith(
                ("|", "&", ";", "(", "{", "then", "do", "else")
            )
            return "EXECQUOTED" if at_command else '""'

        line = re.sub(r'"((?:[^"\\$`]|\\.|\$(?!\())*)"', _blank, line)
        line = re.sub(r"\s#.*$", "", line)  # a trailing comment
        for part in re.split(r"\|\||&&|;|\||\$\(|`|\(|\{", line):
            tokens = part.split()
            while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
                tokens.pop(0)
            if tokens:
                word = tokens[0].rstrip(")'\"")
                # a case-arm pattern (`*"x"*)`) or a bare `)` is data, not a command
                if word and not word.startswith(("*", ")")):
                    words.append(word)
    return words


def is_shell_prose_test(source):
    """6. prose-assertion (shell) — a `*.test.sh` that names a Markdown file
    and runs nothing but text commands (`grep`, `sed`, `case`, `test`, ...)
    or functions it defines itself."""
    code = "\n".join(l for l in source.splitlines() if not l.strip().startswith("#"))
    if not PROSE_FILE.search(code):
        return False
    # The repo root a prose test reads its file from is a path, not code under test.
    source = source.replace("$(git rev-parse --show-toplevel)", ".")
    defined = set(
        re.findall(r"^\s*(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\)", source, re.M)
    )
    for word in _shell_command_words(source):
        if word not in SHELL_OK_WORDS and word not in defined:
            return False
    return True
