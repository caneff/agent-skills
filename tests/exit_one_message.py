"""The reader behind `exit_one_message_test.py`: which `returncode == 1` asserts stand alone."""

import ast

STREAMS = ("stderr", "stdout")


def bare_exit_ones(source):
    """Line numbers of the asserts in `source` that expect `<run>.returncode == 1` and are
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
        for run in _exit_one_runs(node.test):
            start, end = _binding(run, node.lineno, assigns)
            names = _read_from(run, assigns, start, end)
            if not any(
                start <= other.lineno < end and _witnesses(other.test, run, names)
                for other in asserts
            ):
                yield node.lineno


def _exit_one_runs(test):
    for node in ast.walk(test):
        if not (isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.Eq)):
            continue
        sides = [node.left, node.comparators[0]]
        for run, one in (sides, sides[::-1]):
            if (
                isinstance(run, ast.Attribute)
                and run.attr == "returncode"
                and isinstance(one, ast.Constant)
                and one.value == 1
            ):
                yield run.value


def _binding(run, line, assigns):
    """The lines from `run`'s assignment before `line` up to its next one."""
    bound = [
        a.lineno
        for a in assigns
        if isinstance(run, ast.Name)
        and any(isinstance(t, ast.Name) and t.id == run.id for t in a.targets)
    ]
    start = max((n for n in bound if n <= line), default=0)
    end = min((n for n in bound if n > line), default=float("inf"))
    return start, end


def _is_stream(node, run):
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
        return True
    if not isinstance(test, ast.Compare):
        return False  # truthiness: a traceback is not empty
    sides = [test.left, *test.comparators]
    values = [s.value for s in sides if isinstance(s, ast.Constant)]
    if isinstance(test.ops[0], ast.NotIn):
        return "Traceback" in values  # any other absence holds on a crash
    if isinstance(test.ops[0], (ast.NotEq, ast.IsNot)):
        return False
    if "" in values:  # a traceback leaves stdout empty, never stderr
        return any(_is_stream(s, run) and s.attr == "stderr" for s in sides)
    return True
