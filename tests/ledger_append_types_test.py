"""No suite runs `review_ledger.py append --type <t>` with a `<t>` that
`append` refuses, unless it asserts the refusal (#2586). #2582 retired two
types and three suites kept appending them.

A type is read off the word after `--type`, in a Python call, list or tuple
and on a shell line holding `append`. A Python value that is a name is
followed back to the literals it is assigned or its helper is called with,
its `parametrize` list, its loop or `map`. A value that cannot be read that
way is reported too: a type nobody can read is not a type known to be
accepted. The refusal counts as asserted when the function holding the
literal says `invalid choice: '<t>'` (or interpolates the name)."""

# all.sh: repo-wide (reads every suite)

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "multi-axis-code-review"))
sys.path.insert(0, str(ROOT / "tests"))

from review_ledger import APPEND_CHOICES
from tracked_scan import is_suite_code, tracked

SHELL_TYPE = re.compile(r"""--type[ =]+["']?([^\s"';|&)]+)""")
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def asserted(text, value, name=None):
    """Whether `text` expects `append` to refuse `value`, said by value or
    by `name`."""
    wanted = [f"invalid choice: '{value}'"]
    if name:
        wanted.append(f"invalid choice: '{{{name}}}'")
    return any(w in text for w in wanted)


def shell_types(text):
    """(line, value) for each `append --type` on a shell line; None for an expansion."""
    text = re.sub(r"(?m)^\s*#.*$", "", text)
    number = 1
    for line in text.replace("\\\n", " \0").split("\n"):
        if re.search(r"\bappend\b", line):
            for value in SHELL_TYPE.findall(line):
                yield number, None if "$" in value else value
        number += 1 + line.count("\0")


class Module:
    def __init__(self, path, text):
        self.path, self.text = path, text
        self.tree = ast.parse(text, path)
        self.parents = {
            child: node
            for node in ast.walk(self.tree)
            for child in ast.iter_child_nodes(node)
        }

    def above(self, node):
        while node in self.parents:
            node = self.parents[node]
            yield node

    def types(self):
        """The node after each `--type` word, or the word itself for
        `--type=<t>`."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                words = node.args
            elif isinstance(node, (ast.List, ast.Tuple)):
                words = node.elts
            else:
                continue
            for i, word in enumerate(words):
                if not (isinstance(word, ast.Constant) and isinstance(word.value, str)):
                    continue
                typed = word.value.removeprefix("--type=")
                if word.value == "--type" and i + 1 < len(words):
                    yield words[i + 1]
                elif typed and typed != word.value:
                    literal = ast.copy_location(ast.Constant(typed), word)
                    self.parents[literal] = word
                    yield literal

    def segment(self, node):
        """The source of the function holding `node`, or of `node` at module level."""
        owner = next((a for a in self.above(node) if isinstance(a, FUNCS)), node)
        return ast.get_source_segment(self.text, owner)


def positional(func):
    return [p.arg for p in func.args.posonlyargs + func.args.args]


def parameters(func):
    return positional(func) + [p.arg for p in func.args.kwonlyargs]


def default_of(func, name):
    a = func.args
    ordered = a.posonlyargs + a.args
    pairs = dict(
        zip(ordered[len(ordered) - len(a.defaults) :], a.defaults, strict=True)
    )
    pairs.update(zip(a.kwonlyargs, a.kw_defaults, strict=True))
    return next((d for p, d in pairs.items() if p.arg == name), None)


def row_cells(row, width):
    """The cells of one `parametrize` row, `pytest.param(...)` or plain."""
    if isinstance(row, ast.Call) and getattr(row.func, "attr", None) == "param":
        return row.args
    return row.elts if width > 1 and isinstance(row, (ast.Tuple, ast.List)) else [row]


def parametrized(func, name):
    """The nodes a `parametrize` mark on `func` gives `name`, or None when
    there is none."""
    for mark in func.decorator_list:
        if not (
            isinstance(mark, ast.Call)
            and getattr(mark.func, "attr", None) == "parametrize"
            and len(mark.args) > 1
            and isinstance(mark.args[0], ast.Constant)
        ):
            continue
        names = [n.strip() for n in mark.args[0].value.split(",")]
        if name not in names:
            continue
        if not isinstance(mark.args[1], (ast.List, ast.Tuple)):
            return [mark.args[1]]
        if len(names) == 1:
            return [cell for row in mark.args[1].elts for cell in row_cells(row, 1)]
        column = names.index(name)
        out = []
        for row in mark.args[1].elts:
            cells = row_cells(row, len(names))
            out.append(cells[column] if column < len(cells) else row)
        return out
    return None


def call_sites(module, modules, func):
    """(module, call) for each call of `func`'s name, in its own module and in
    those that import from it."""
    stem = Path(module.path).stem
    users = [module] + [
        m
        for m in modules
        if m is not module
        and any(
            isinstance(n, ast.ImportFrom) and n.module == stem for n in ast.walk(m.tree)
        )
    ]
    for user in users:
        for call in ast.walk(user.tree):
            if isinstance(call, ast.Call) and func.name in (
                getattr(call.func, "id", None),
                getattr(call.func, "attr", None),
            ):
                yield user, call


def argument(call, func, name):
    """The node `call` binds to `name`, or `func`'s default, or None: a call
    too short to bind a required parameter is a namesake."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    ordered = positional(func)
    if ordered[:1] in (["self"], ["cls"]):
        ordered = ordered[1:]
    if name in ordered and ordered.index(name) < len(call.args):
        return call.args[ordered.index(name)]
    return default_of(func, name)


def elements(node):
    """What iterating `node` gives: its items when written out, else itself."""
    return getattr(node, "elts", [node])


def assigned(scope, name):
    """The values `scope`'s own statements assign `name`, every one of them."""
    pending = list(scope.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (*FUNCS, ast.ClassDef, ast.Lambda)):
            continue
        targets = getattr(node, "targets", [getattr(node, "target", None)])
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and any(
            getattr(t, "id", None) == name for t in targets
        ):
            yield node.value
        pending += ast.iter_child_nodes(node)


def looped(scope, name):
    """The iterable a `for` or a comprehension at `scope` draws `name` from."""
    loops = [scope] if isinstance(scope, ast.For) else []
    for loop in loops + getattr(scope, "generators", []):
        if getattr(loop.target, "id", None) == name:
            return loop.iter
    return None


def mapped(module, scope):
    """The iterable `map` feeds the lambda `scope`, or None."""
    call = module.parents.get(scope)
    if not isinstance(call, ast.Call) or len(call.args) != 2:
        return None
    called = getattr(call.func, "attr", getattr(call.func, "id", None))
    return call.args[1] if called == "map" else None


def sources_of(module, modules, node):
    """(module, node) for what the name `node` can hold, found in the nearest
    scope that binds it; nothing when that cannot be read."""
    name = node.id
    for scope in module.above(node):
        loop = looped(scope, name)
        if loop is not None:
            return [(module, n) for n in elements(loop)]
        if isinstance(scope, ast.Lambda) and name in parameters(scope):
            fed = mapped(module, scope)
            return [] if fed is None else [(module, n) for n in elements(fed)]
        if not isinstance(scope, (*FUNCS, ast.Module)):
            continue
        local = [(module, n) for n in assigned(scope, name)]
        if isinstance(scope, FUNCS) and name in parameters(scope):
            # A parameter the body rebinds holds more than its callers pass.
            if local:
                return []
            marked = parametrized(scope, name)
            if marked is not None:
                return [(module, n) for n in marked]
            passed = (
                (user, argument(call, scope, name))
                for user, call in call_sites(module, modules, scope)
            )
            return [(user, n) for user, n in passed if n is not None]
        if local:
            return local
    return []


def values(module, modules, node, seen=()):
    """(module, node, value, name) for each literal `node` can be; `value` is
    None where that cannot be read. `name` is the variable it came through."""
    if isinstance(node, ast.Constant):
        return [(module, node, node.value, None)]
    unread = [(module, node, None, None)]
    if not isinstance(node, ast.Name) or (module.path, node.id, node.lineno) in seen:
        return unread
    seen = (*seen, (module.path, node.id, node.lineno))
    found = [
        (user, literal, value, node.id)
        for user, source in sources_of(module, modules, node)
        for user, literal, value, _ in values(user, modules, source, seen)
    ]
    return found or unread


def refused(sources):
    """[(path, line, value)] for each type a suite appends that `append`
    refuses and the suite does not expect it to; `value` is None when the type
    cannot be read. `sources` maps a path to its text."""
    found = set()
    for path, text in sources.items():
        if path.endswith(".test.sh"):
            found |= {
                (path, line, value)
                for line, value in shell_types(text)
                if value not in APPEND_CHOICES and not asserted(text, value)
            }
    modules = [Module(p, t) for p, t in sources.items() if p.endswith(".py")]
    for module in modules:
        # Every ledger append says `append`; another tool's `--type` in a file
        # that never does is not this test's business.
        if "append" not in module.text:
            continue
        for node in module.types():
            for user, literal, value, name in values(module, modules, node):
                if value in APPEND_CHOICES:
                    continue
                if value is not None and asserted(user.segment(literal), value, name):
                    continue
                found.add((user.path, literal.lineno, value))
    return sorted(found, key=lambda f: (f[0], f[1], str(f[2])))


def suite_sources():
    """path -> text of every suite `tests/all.sh` discovers, and of the
    Python test helpers, where a helper that appends may live."""
    listed = subprocess.run(
        ["bash", "tests/all.sh", "--list"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    paths = {p for p in listed if p.endswith(("_test.py", ".test.sh"))}
    paths |= {
        p
        for p in (raw.decode() for raw in tracked(ROOT, "*.py"))
        if is_suite_code(ROOT, p)
    }
    return {p: (ROOT / p).read_text() for p in sorted(paths)}


def test_no_suite_appends_a_refused_type():
    sources = suite_sources()
    assert "docs/research/review_ledger_escapes_test.py" in sources
    assert "multi-axis-code-review/witness-check.test.sh" in sources
    assert refused(sources) == []


HELPER = """
# review_ledger
def skip(repo, ticket, rtype):
    repo.run("append", "--ticket", ticket, "--type", rtype)

def test_x(repo):
    skip(repo, 12, "gemini-gate")
"""


@pytest.mark.parametrize(
    "source, value",
    [
        pytest.param(
            'def test_x(e):\n    e.run("append", "--type", "gemini-gate")\n',
            "gemini-gate",
            id="call-args",
        ),
        pytest.param(
            'def test_x():\n    run(["append", "--type", "gemini-audit"])\n',
            "gemini-audit",
            id="list",
        ),
        pytest.param(
            'def test_x():\n    run("append", "--type=gemini-gate")\n',
            "gemini-gate",
            id="equals",
        ),
        pytest.param(HELPER, "gemini-gate", id="helper"),
        pytest.param(
            "class R:\n"
            "    def add(self, t, rtype='gemini-gate'):\n"
            '        self.run("append", "--type", rtype)\n'
            "def test_x(r):\n    r.add(1)\n",
            "gemini-gate",
            id="default",
        ),
        pytest.param(
            '@pytest.mark.parametrize("t", ["spec", "gemini-gate"])\n'
            'def test_x(e, t):\n    e.run("append", "--type", t)\n',
            "gemini-gate",
            id="parametrize",
        ),
        pytest.param(
            '@pytest.mark.parametrize("n, t", [(1, "gemini-gate")])\n'
            'def test_x(e, n, t):\n    e.run("append", "--type", t)\n',
            "gemini-gate",
            id="parametrize-tuple",
        ),
        pytest.param(
            'def test_x(e):\n    for t in ("spec", "gemini-gate"):\n'
            '        e.run("append", "--type", t)\n',
            "gemini-gate",
            id="for-loop",
        ),
        pytest.param(
            'def add(t):\n    run("append", "--type", t)\n'
            'def test_x(pool):\n    pool.map(lambda t: add(t), ("gemini-gate",))\n',
            "gemini-gate",
            id="map-lambda",
        ),
        pytest.param(
            'T = "gemini-gate"\ndef test_x():\n    run("append", "--type", T)\n',
            "gemini-gate",
            id="module-name",
        ),
        pytest.param(
            'T = "spec"\ndef test_x():\n    T = "gemini-gate"\n'
            '    run("append", "--type", T)\n',
            "gemini-gate",
            id="local-shadows-module",
        ),
        pytest.param(
            'T = "spec"\nT = "gemini-gate"\ndef test_x():\n'
            '    run("append", "--type", T)\n',
            "gemini-gate",
            id="module-reassigned",
        ),
        pytest.param(
            'T = "spec"\ndef test_x():\n'
            '    [run("append", "--type", T) for T in ("gemini-gate",)]\n',
            "gemini-gate",
            id="comprehension",
        ),
        pytest.param(
            'def add(t):\n    t = t or "spec"\n    run("append", "--type", t)\n'
            'def test_x():\n    add("gemini-gate")\n',
            None,
            id="parameter-rebound",
        ),
        pytest.param(
            'def test_x(e):\n    e.run("append", "--type", pick())\n',
            None,
            id="unreadable-call",
        ),
        pytest.param(
            'def add(t):\n    run("append", "--type", t)\n',
            None,
            id="helper-nobody-calls",
        ),
        pytest.param(
            'def test_x(e):\n    e.run("append", "--type", "gemini-gate")\n'
            "    assert \"invalid choice: 'gemini-audit'\" in e.err\n",
            "gemini-gate",
            id="asserts-another-type",
        ),
    ],
)
def test_a_refused_or_unreadable_type_is_reported(source, value):
    found = refused({"a_test.py": "# review_ledger\n" + source})
    assert [v for _, _, v in found] == [value]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            'def test_x(e):\n    e.run("append", "--type", "spec")\n', id="accepted"
        ),
        pytest.param(
            'def test_x(e):\n    r = e.run("append", "--type", "gemini-gate")\n'
            "    assert \"invalid choice: 'gemini-gate'\" in r.stderr\n",
            id="asserted",
        ),
        pytest.param(
            '@pytest.mark.parametrize("t", ["gemini-gate"])\n'
            'def test_x(e, t):\n    r = e.run("append", "--type", t)\n'
            "    assert f\"invalid choice: '{t}'\" in r.stderr\n",
            id="asserted-by-name",
        ),
        pytest.param(
            'def add(e, t):\n    return e.run("append", "--type", t)\n'
            "def test_x(e):\n"
            '    assert_refused(add(e, "nope"), "invalid choice: \'nope\'")\n',
            id="asserted-at-the-call-site",
        ),
        pytest.param(
            'def add(a, t):\n    run("append", "--type", t)\n'
            'def test_x(rows):\n    add(1, "spec")\n    rows.add("x")\n',
            id="a-namesake-too-short-to-bind",
        ),
        pytest.param(
            'def test_x(e):\n    r = e.run("append", "--type=gemini-gate")\n'
            "    assert \"invalid choice: 'gemini-gate'\" in r.stderr\n",
            id="asserted-equals-spelling",
        ),
        pytest.param(
            'def test_x(w):\n    assert not w.startswith("--type=")\n',
            id="a-bare-prefix",
        ),
    ],
)
def test_an_accepted_or_asserted_type_passes(source):
    assert refused({"a_test.py": "# review_ledger\n" + source}) == []


def test_a_suite_is_scanned_whether_or_not_it_names_the_ledger():
    source = 'def test_x(env):\n    env.run("append", "--type", "gemini-gate")\n'
    assert refused({"a_test.py": source}) == [("a_test.py", 2, "gemini-gate")]
    script = "ledger append --type gemini-gate\n"
    assert refused({"a.test.sh": script}) == [("a.test.sh", 1, "gemini-gate")]


def test_a_helper_in_another_module_is_followed_to_its_callers():
    sources = {
        "h_support.py": '# review_ledger\ndef add(t):\n    run("append", "--type", t)\n',
        "a_test.py": "from h_support import add\ndef test_x():\n    add('gemini-gate')\n",
    }
    assert refused(sources) == [("a_test.py", 3, "gemini-gate")]


@pytest.mark.parametrize(
    "script, value",
    [
        ("python3 review_ledger.py append --type gemini-gate\n", "gemini-gate"),
        (
            'python3 "$REVIEW_LEDGER" append \\\n  --type="gemini-audit"\n',
            "gemini-audit",
        ),
        ('python3 review_ledger.py append --type "$t"\n', None),
    ],
)
def test_a_shell_suite_is_scanned(script, value):
    found = refused({"a.test.sh": "# review_ledger\n" + script})
    assert [v for _, _, v in found] == [value]


@pytest.mark.parametrize(
    "script",
    [
        "# review_ledger append --type gemini-gate\n",
        "python3 review_ledger.py append --type spec\n",
        "python3 review_ledger.py append --type gemini-gate 2>err\ngrep -q \"invalid choice: 'gemini-gate'\" err\n",
    ],
)
def test_a_shell_suite_that_is_fine_passes(script):
    assert refused({"a.test.sh": script}) == []
