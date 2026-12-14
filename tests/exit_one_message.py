"""The reader behind `exit_one_message_test.py`: which failed-run asserts stand alone."""

import ast

STREAMS = ("stderr", "stdout")
# calls that hold of a traceback, or of nothing at all
VACUOUS = ("all", "bool", "isinstance", "len", "repr", "str")


def bare_exit_ones(source):
    """Line numbers of the asserts in `source` that expect `<run>` to have failed and are
    joined by no assert, in the same function and on the same binding of `<run>`, that a
    traceback would fail."""
    found = set()
    for function in ast.walk(ast.parse(source)):
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.update(_in_function(function))
    return sorted(found)


def _in_function(function):
    nodes = list(ast.walk(function))
    asserts = [n for n in nodes if isinstance(n, ast.Assert)]
    assigns = [n for n in nodes if isinstance(n, ast.Assign)]
    for node in asserts:
        for run in _failed_runs(node.test):
            start, end = _binding(run, node.lineno, nodes)
            names = _read_from(run, assigns, start, end)
            if not any(
                start <= other.lineno < end and _witnesses(other.test, run, names)
                for other in asserts
            ):
                yield node.lineno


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


def _is_stream(node, run):
    if any(isinstance(n, ast.Call) for n in ast.walk(run)):
        return False  # the same call written twice is two runs
    return (
        isinstance(node, ast.Attribute)
        and node.attr in STREAMS
        and ast.dump(node.value) == ast.dump(run)
    )


def _mentions(tree, run, names):
    return any(
        _is_stream(n, run) or (isinstance(n, ast.Name) and n.id in names)
        for n in ast.walk(tree)
    )


def _read_from(run, assigns, start, end):
    """Names holding something cut from `run`'s output."""
    names = set()
    for a in sorted(assigns, key=lambda a: a.lineno):
        if start <= a.lineno < end and _mentions(a.value, run, names):
            names.update(
                n.id for t in a.targets for n in ast.walk(t) if isinstance(n, ast.Name)
            )
    return names


def _witnesses(test, run, names):
    """True when `test` holds only if the run's output says something a traceback would not."""
    if isinstance(test, ast.BoolOp):
        return any(_witnesses(value, run, names) for value in test.values)
    if not _mentions(test, run, names):
        return False
    if isinstance(test, ast.Call):
        return not (isinstance(test.func, ast.Name) and test.func.id in VACUOUS)
    if not isinstance(test, ast.Compare):
        return False  # truthiness: a traceback is not empty
    sides = [test.left, *test.comparators]
    if isinstance(test.ops[0], ast.NotIn):  # any other absence holds on a crash
        return _says(sides[0], "Traceback") and _is_stderr(sides[1], run)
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
