"""The reader behind `exit_one_message_test.py`: which failed-run asserts stand alone."""

# test-only: exit_one_message_test.py's reader

import ast
from pathlib import Path

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
RUNNERS = ("Popen", "call", "check_call", "check_output", "run")
STREAMS = ("stderr", "stdout")
# calls that hold of a traceback, or of nothing at all
VACUOUS = ("all", "bool", "isinstance", "len", "repr", "str")


def bare_failed_runs(source, path=None):
    """Line numbers of the asserts in `source` that expect `<run>` to have failed and are
    joined by no assert, in the same function and on the same binding of `<run>`, that a
    traceback would fail. An `in` match on stderr is not one: a traceback prints the failing
    source line, so it can hold the word; `"Traceback" not in <run>.stderr` beside it is,
    where `<run>` is shown to be a Python run (`_PythonRuns`): a Node or shell crash never
    prints "Traceback". `path` is where `source` lives; without it no import is followed."""
    found = set()
    tree = ast.parse(source)
    python_runs = _PythonRuns(tree, path)
    for function in ast.walk(tree):
        if isinstance(function, FUNCTIONS):
            found.update(_in_function(function, python_runs))
    return sorted(found)


def _in_function(function, python_runs):
    nodes = list(ast.walk(function))
    asserts = [n for n in nodes if isinstance(n, ast.Assert)]
    assigns = [n for n in nodes if isinstance(n, ast.Assign)]
    for node in asserts:
        for run in _failed_runs(node.test):
            start, end = _binding(run, node.lineno, nodes)
            names = _read_from(run, assigns, start, end)
            errors = _read_from(run, assigns, start, end, ("stderr",))
            python = python_runs.python(run, function, start)
            if not any(
                start <= other.lineno < end
                and _witnesses(other.test, run, names, errors, python)
                for other in asserts
            ):
                yield node.lineno


class _PythonRuns:
    """Whether a run is a Python one, read from the source: its argv starts with
    `sys.executable`, `python` or `python3`, itself or through the helpers it was
    returned by, in the file or imported with `from` from beside it. A run that is not
    read this way is not shown to be Python."""

    def __init__(self, tree, path):
        imported = _imported(tree, path)
        self.trees = [tree, *imported.values()]
        self.names = {  # name -> the module `source` imports it from
            alias.asname or alias.name: (imported[node.module], alias.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module in imported
            for alias in node.names
        }

    def python(self, run, function, line):
        """True when `run`, bound at `line` of `function`, is a Python run."""
        if isinstance(run, ast.Call):
            return self._python_call(run, function, frozenset()) is True
        if not isinstance(run, ast.Name):
            return False
        values = [a.value for a in _assigns(function, run.id) if a.lineno == line]
        return (
            bool(values) and self._python_call(values[0], function, frozenset()) is True
        )

    def _python_call(self, call, scope, seen):
        """True for a Python run, False for any other, None where `call` runs nothing."""
        if not isinstance(call, ast.Call):
            return None
        func = call.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in RUNNERS
            and ast.unparse(func.value) == "subprocess"
        ):
            return bool(call.args) and self._python_argv(call.args[0], scope)
        if isinstance(func, ast.Name):
            return self._python_named(func.id, False, seen)
        if isinstance(func, ast.Attribute):
            return self._python_named(func.attr, True, seen)
        return None

    def _python_named(self, name, method, seen):
        """`_python_call` over what `name` can be: any method of that name, or the function
        the file defines, else the one it imports."""
        trees = self.trees
        if not method:
            own = [f for f in _definitions(trees[0], False) if f.name == name]
            if own:
                trees = trees[:1]
            elif name in self.names:
                tree, name = self.names[name]
                trees = [tree]
        return _all(
            self._python_returns(f, seen)
            for tree in trees
            for f in _definitions(tree, method)
            if f.name == name
        )

    def _python_returns(self, function, seen):
        """`_python_call` over everything `function` returns or yields, nested functions
        included. False too where one branch is Python and another calls something no
        run can be read from: that other branch may be the one the test takes."""
        if function in seen:
            return None
        seen = seen | {function}
        answers, unread = [], False
        for node in ast.walk(function):
            if not isinstance(node, (ast.Return, ast.Yield)) or node.value is None:
                continue
            branches = [node.value]
            if isinstance(node.value, ast.Name):  # each binding is a branch
                branches = [a.value for a in _assigns(function, node.value.id)]
            for branch in branches:
                parts = list(ast.walk(branch))
                for name in [n.id for n in parts if isinstance(n, ast.Name)]:
                    parts += [a.value for a in _assigns(function, name)]
                answer = _all(self._python_call(p, function, seen) for p in parts)
                if answer is None:
                    unread = unread or any(isinstance(p, ast.Call) for p in parts)
                else:
                    answers.append(answer)
        python = _all(answers)
        return False if python and unread else python

    def _python_argv(self, node, scope):
        """True when the command `node` starts with a Python interpreter."""
        if isinstance(node, (ast.List, ast.Tuple)):
            return bool(node.elts) and self._python_argv(node.elts[0], scope)
        if isinstance(node, ast.Starred):
            return self._python_argv(node.value, scope)
        if isinstance(node, ast.BinOp):
            return self._python_argv(node.left, scope)
        if isinstance(node, ast.Name):
            values = [a.value for a in _assigns(scope, node.id)]
            if not values and node.id not in _parameters(scope):
                values = [  # a module-level constant
                    a.value
                    for tree in self.trees
                    for a in tree.body
                    if isinstance(a, ast.Assign) and a in _assigns(tree, node.id)
                ]
            return bool(values) and all(
                not isinstance(v, ast.Name) and self._python_argv(v, scope)
                for v in values
            )
        if isinstance(node, ast.Constant):
            return node.value in ("python", "python3")
        return ast.unparse(node) == "sys.executable"


def _parameters(scope):
    return {n.arg for n in ast.walk(scope) if isinstance(n, ast.arg)}


def _all(answers):
    """False if any is False, True if one is True and none False, else None."""
    answers = [a for a in answers if a is not None]
    return all(answers) if answers else None


def _definitions(tree, method):
    """The methods of `tree`'s classes, or every other function in it."""
    methods = [
        f
        for c in ast.walk(tree)
        if isinstance(c, ast.ClassDef)
        for f in c.body
        if isinstance(f, FUNCTIONS)
    ]
    if method:
        return methods
    return [f for f in ast.walk(tree) if isinstance(f, FUNCTIONS) and f not in methods]


def _assigns(scope, name):
    """The assignments in `scope` that bind `name`, alone or in a tuple."""
    return [
        a
        for a in ast.walk(scope)
        if isinstance(a, ast.Assign)
        and any(
            isinstance(n, ast.Name) and n.id == name
            for t in a.targets
            for n in ast.walk(t)
        )
    ]


def _imported(tree, path):
    """{module name: parsed module} for each `from <name> import` of a file beside `path`."""
    if path is None:
        return {}
    files = {
        node.module: Path(path).parent / f"{node.module}.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    return {
        name: ast.parse(file.read_text(encoding="utf-8"))
        for name, file in files.items()
        if file.is_file()
    }


def _failed_runs(test):
    """The `<run>`s that `test` expects to have failed: `returncode == 1`, `!= 0`, or bare."""
    for node in ast.walk(test):
        if not isinstance(node, ast.Compare):
            continue
        for op, code in ((ast.Eq, 1), (ast.NotEq, 0)):
            if not isinstance(node.ops[0], op):
                continue
            sides = [node.left, node.comparators[0]]
            for run, other in (sides, sides[::-1]):
                if _is_returncode(run) and _says(other, code):
                    yield run.value
    yield from (node.value for node in _truths(test) if _is_returncode(node))


def _truths(test):
    """`test` and the operands of its `and`/`or`: what is asserted for its truthiness."""
    if isinstance(test, ast.BoolOp):
        for value in test.values:
            yield from _truths(value)
    else:
        yield test


def _is_returncode(node):
    return isinstance(node, ast.Attribute) and node.attr == "returncode"


def _binding(run, line, nodes):
    """The lines from where `run` was bound before `line` up to where it is next."""
    bound = [
        n.lineno
        for n in nodes
        if isinstance(run, ast.Name)
        and isinstance(n, ast.Name)
        and isinstance(n.ctx, ast.Store)
        and n.id == run.id
    ]
    start = max((n for n in bound if n <= line), default=0)
    end = min((n for n in bound if n > line), default=float("inf"))
    return start, end


def _is_stream(node, run, streams=STREAMS):
    if any(isinstance(n, ast.Call) for n in ast.walk(run)):
        return False  # the same call written twice is two runs
    return (
        isinstance(node, ast.Attribute)
        and node.attr in streams
        and ast.dump(node.value) == ast.dump(run)
    )


def _mentions(tree, run, names, streams=STREAMS):
    return any(
        _is_stream(n, run, streams) or (isinstance(n, ast.Name) and n.id in names)
        for n in ast.walk(tree)
    )


def _read_from(run, assigns, start, end, streams=STREAMS):
    """Names holding something cut from `run`'s output."""
    names = set()
    for a in sorted(assigns, key=lambda a: a.lineno):
        if start <= a.lineno < end and _mentions(a.value, run, names, streams):
            names.update(
                n.id for t in a.targets for n in ast.walk(t) if isinstance(n, ast.Name)
            )
    return names


def _searches_stderr(test, run, errors):
    """True when `test` is an `in` match over what `run` wrote to stderr, `any()` included."""

    def read(node):
        return _mentions(node, run, errors, ("stderr",))

    if isinstance(test, ast.Compare):
        return isinstance(test.ops[0], ast.In) and read(test.comparators[0])
    return (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "any"
        and any(isinstance(n, ast.In) for n in ast.walk(test))
        and read(test)
    )


def _witnesses(test, run, names, errors, python):
    """True when `test` holds only if the run's output says something a traceback would not."""
    if isinstance(test, ast.BoolOp):
        return any(
            _witnesses(value, run, names, errors, python) for value in test.values
        )
    if _searches_stderr(test, run, errors) or not _mentions(test, run, names):
        return False
    if isinstance(test, ast.Call):
        return not (isinstance(test.func, ast.Name) and test.func.id in VACUOUS)
    if not isinstance(test, ast.Compare):
        return False  # truthiness: a traceback is not empty
    sides = [test.left, *test.comparators]
    if isinstance(test.ops[0], ast.NotIn):  # any other absence holds on a crash
        return python and _says(sides[0], "Traceback") and _is_stderr(sides[1], run)
    if isinstance(test.ops[0], (ast.NotEq, ast.IsNot)):
        return False
    if any(_is_empty(s) for s in sides):  # a crash leaves stdout empty, never stderr
        return len(sides) == 2 and any(_is_stderr(s, run) for s in sides)
    return True


def _is_stderr(node, run):
    return _is_stream(node, run) and node.attr == "stderr"


def _says(node, value):
    return isinstance(node, ast.Constant) and node.value == value


def _is_empty(node):
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return isinstance(node, ast.Constant) and node.value in ("", b"", 0)
