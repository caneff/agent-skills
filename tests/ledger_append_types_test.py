"""No suite runs `review_ledger.py append --type <t>` with a `<t>` that `append` refuses, unless
it asserts the refusal (#2586). #2582 retired two types and three suites kept appending them.

A type is read off the word after `--type`, in a Python call, list or tuple and on a shell
line. A Python value that is a name is followed back to the literals its helper is called with,
its `parametrize` list, its loop or `map`. A value that cannot be read that way is reported too:
a type nobody can read is not a type known to be accepted. The refusal counts as asserted when
the function holding the literal says `invalid choice: '<t>'` (or interpolates the name)."""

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
    """Whether `text` expects `append`'s refusal of `value`, spelled out or by `name`."""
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
        """The node after each `--type` word, or the word itself for `--type=<t>`."""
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
                if word.value == "--type" and i + 1 < len(words):
                    yield words[i + 1]
                elif word.value.startswith("--type=") and word.value != "--type=":
                    yield ast.copy_location(ast.Constant(word.value[7:]), word)

    def segment(self, node):
        """The source of the function holding `node`, or of `node` at module level."""
        owner = next((a for a in self.above(node) if isinstance(a, FUNCS)), node)
        return ast.get_source_segment(self.text, owner)


def parameters(func):
    a = func.args
    return [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]


def default_of(func, name):
    a = func.args
    positional = a.posonlyargs + a.args
    pairs = dict(
        zip(positional[len(positional) - len(a.defaults) :], a.defaults, strict=True)
    )
    pairs.update(zip(a.kwonlyargs, a.kw_defaults, strict=True))
    return next((d for p, d in pairs.items() if p.arg == name), None)


def row_cells(row, width):
    """The cells of one `parametrize` row, `pytest.param(...)` or plain."""
    if isinstance(row, ast.Call) and getattr(row.func, "attr", None) == "param":
        return row.args
    return row.elts if width > 1 and isinstance(row, (ast.Tuple, ast.List)) else [row]


def parametrized(func, name):
    """The nodes a `parametrize` mark on `func` gives `name`, or None when there is none."""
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
    """(module, node) for the argument each call of `func` passes it, in its own module and in
    those that import from it. A call too short to bind a required parameter is a namesake."""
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
    """The node `call` binds to `name`, or `func`'s default, or None."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    positional = [p.arg for p in func.args.posonlyargs + func.args.args]
    if positional[:1] in (["self"], ["cls"]):
        positional = positional[1:]
    if name in positional and positional.index(name) < len(call.args):
        return call.args[positional.index(name)]
    return default_of(func, name)


def values(module, modules, node, seen=()):
    """(module, node, value, name) for each literal `node` can be; `value` is None where
    that cannot be read. `name` is the variable it was read through, if any."""
    unread = [(module, node, None, None)]
    if isinstance(node, ast.Constant):
        return [(module, node, node.value, None)]
    if not isinstance(node, ast.Name) or (module.path, node.id, node.lineno) in seen:
        return unread
    name = node.id
    seen = (*seen, (module.path, name, node.lineno))

    def each(user, nodes):
        found = [v for n in nodes for v in values(user, modules, n, seen)]
        return [(m, n, v, name) for m, n, v, _ in found]

    for scope in module.above(node):
        if isinstance(scope, ast.For) and getattr(scope.target, "id", None) == name:
            return each(module, getattr(scope.iter, "elts", [scope.iter]))
        if isinstance(
            scope, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
        ):
            for loop in scope.generators:
                if getattr(loop.target, "id", None) == name:
                    return each(module, getattr(loop.iter, "elts", [loop.iter]))
        if isinstance(scope, ast.Lambda) and name in parameters(scope):
            mapping = module.parents.get(scope)
            if (
                isinstance(mapping, ast.Call)
                and getattr(mapping.func, "attr", getattr(mapping.func, "id", None))
                == "map"
                and len(mapping.args) == 2
            ):
                return each(module, getattr(mapping.args[1], "elts", [mapping.args[1]]))
            return unread
        if isinstance(scope, FUNCS) and name in parameters(scope):
            marked = parametrized(scope, name)
            if marked is not None:
                return each(module, marked)
            found = []
            for user, call in call_sites(module, modules, scope):
                passed = argument(call, scope, name)
                if passed is not None:
                    found += each(user, [passed])
            return found or unread
    for statement in module.tree.body:
        if isinstance(statement, ast.Assign) and name in (
            getattr(t, "id", None) for t in statement.targets
        ):
            return each(module, [statement.value])
    return unread


def refused(sources):
    """[(path, line, value)] for each type a suite appends that `append` refuses and the suite
    does not expect it to; `value` is None when the type cannot be read. `sources` maps a path
    to its text."""
    found = set()
    for path, text in sources.items():
        if path.endswith(".test.sh") and "review_ledger" in text:
            found |= {
                (path, line, value)
                for line, value in shell_types(text)
                if value not in APPEND_CHOICES and not asserted(text, value)
            }
    modules = [Module(p, t) for p, t in sources.items() if p.endswith(".py")]
    ledger = {m.path for m in modules if "review_ledger" in m.text}
    stems = {Path(p).stem for p in ledger}
    for module in modules:
        imports = {
            n.module for n in ast.walk(module.tree) if isinstance(n, ast.ImportFrom)
        }
        if module.path not in ledger and not imports & stems:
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
    """path -> text of every suite `tests/all.sh` discovers, and of the Python test helpers,
    where a helper that appends may live."""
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
            'def test_x(w):\n    assert not w.startswith("--type=")\n',
            id="a-bare-prefix",
        ),
    ],
)
def test_an_accepted_or_asserted_type_passes(source):
    assert refused({"a_test.py": "# review_ledger\n" + source}) == []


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
