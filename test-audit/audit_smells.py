#!/usr/bin/env python3
"""The AST detectors of test-audit's pass one: one function per smell, each
taking a test function's AST node. `DETECTORS` lists the per-function ones
`audit.py` runs; the module imports nothing from its siblings."""

import ast

MOCK_NAMES = {"Mock", "MagicMock", "patch"}
# ponytail: 3 is the ceiling. Below it, a test with one or two mocked
# collaborators and real logic in between is normal isolation, not a smell.
MOCK_CEILING = 3


def _name_of(node):
    """Attribute -> its `.attr`, Name -> its `.id`, else None."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    return _name_of(node.func)


def _bare_name(node):
    """`_call_name` with leading underscores stripped. `_assert_*` is the
    private-helper spelling of a delegated assertion, and every detector that
    keys off the `assert` prefix means the same thing by it."""
    name = _call_name(node)
    return name.lstrip("_") if name else name


def _is_unittest_testcase(cls):
    return any(_name_of(base) == "TestCase" for base in cls.bases)


def _test_functions(tree):
    """Yield pytest-style test_* functions: module-level, or methods of a
    class that isn't a unittest.TestCase subclass. unittest is a different
    framework from pytest (different assertion API, different discovery) —
    a TestCase's test_ methods are out of scope here, not silently treated
    as pytest. This is the framework-detection line: filename + test_ name
    alone can't tell pytest from unittest, but the base class can."""
    unittest_ranges = [
        (n.lineno, n.end_lineno)
        for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef) and _is_unittest_testcase(n)
    ]
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name.startswith("test_"):
            if any(start <= node.lineno <= end for start, end in unittest_ranges):
                continue
            yield node


def _is_trivial_assert(node):
    test = node.test
    if isinstance(test, ast.Constant) and test.value is True:
        return True
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.IsNot)
    ):
        comp = test.comparators[0]
        if isinstance(comp, ast.Constant) and comp.value is None:
            return True
    return False


def _assertion_mechanisms(func):
    mechs = []
    for n in ast.walk(func):
        if isinstance(n, ast.Assert):
            mechs.append(n)
        else:
            bare = _bare_name(n)
            # `raises` stays on the raw name: `pytest.raises` is spelled one
            # way, and there is no `_raises` private-helper convention.
            if (bare and bare.startswith("assert")) or _call_name(n) == "raises":
                mechs.append(n)
    return mechs


def is_assertion_free(func):
    mechs = _assertion_mechanisms(func)
    if not mechs:
        return True
    return all(isinstance(m, ast.Assert) and _is_trivial_assert(m) for m in mechs)


def is_tautology(func):
    """2. tautology — asserts a value against itself.

    ponytail: covers the literal self-comparison (`assert x == x`), including
    the case where both sides are the identical call expression (e.g.
    `assert f(x) == f(x)`). The broader form — the test body re-implements
    the function under test with different code and compares — needs
    reading what the implementation actually does, which isn't
    syntactically detectable; that's judgment-pass territory, not this pass.
    """
    for n in ast.walk(func):
        if (
            isinstance(n, ast.Assert)
            and isinstance(n.test, ast.Compare)
            and len(n.test.ops) == 1
            and isinstance(n.test.ops[0], ast.Eq)
        ):
            left, right = n.test.left, n.test.comparators[0]
            if ast.dump(left) == ast.dump(right):
                return True
    return False


def is_mock_the_world(func):
    """3. mock-the-world — many mocks, little real code exercised."""
    mock_calls = real_calls = 0
    for n in ast.walk(func):
        name = _call_name(n)
        if name in MOCK_NAMES:
            mock_calls += 1
        elif name and not _bare_name(n).startswith("assert"):
            real_calls += 1
    return mock_calls >= MOCK_CEILING and mock_calls > real_calls


def _interaction_check(node):
    """`(is_check, receiver)` for an assertion that a mock was called: `assert
    m.called` or `m.assert_called*(...)`. The receiver is the source text of
    `m`, None when the check is not on an attribute."""
    if isinstance(node, ast.Expr):
        node = node.value
    if isinstance(node, ast.Assert):
        test = node.test
        if isinstance(test, ast.Attribute) and test.attr == "called":
            return True, ast.unparse(test.value)
        node = test
    name = _bare_name(node)
    if name and name.startswith("assert_called"):
        func = node.func
        return True, ast.unparse(func.value) if isinstance(
            func, ast.Attribute
        ) else None
    return False, None


def is_interaction_only(func):
    """4. interaction-only assertion — only checks that a mock was called."""
    checks = []
    for n in ast.walk(func):
        if isinstance(n, ast.Assert):
            checks.append(_interaction_check(n)[0])
        elif (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Call)
            and _interaction_check(n.value)[0]
        ):
            checks.append(True)
    if not checks:
        return False
    return all(checks)


STUB_SMELL = "stub asserted called"
STUB_KEYWORDS = frozenset({"return_value", "side_effect"})


def _has_stub_keyword(call):
    return isinstance(call, ast.Call) and any(
        kw.arg in STUB_KEYWORDS for kw in call.keywords
    )


def _patch_decorator_stubs(func):
    """Names of the parameters `@patch(..., return_value=...)` stubs. Decorators
    apply bottom-up, so the bottom one fills the first parameter."""
    patches = [
        d
        for d in reversed(func.decorator_list)
        if isinstance(d, ast.Call) and _call_name(d) in ("patch", "object")
    ]
    params = [a.arg for a in func.args.args if a.arg not in ("self", "cls")]
    return {
        name for name, d in zip(params, patches, strict=False) if _has_stub_keyword(d)
    }


def _stubbed_receivers(func):
    """Source text of every mock the test gives an input to: `m.return_value =`
    or `m.side_effect =` assigns it to `m`; `m = Mock(return_value=...)`, `with
    patch(..., return_value=...) as m` and `@patch(..., return_value=...)` give
    it to `m`."""
    stubbed = _patch_decorator_stubs(func)
    for n in ast.walk(func):
        if isinstance(n, ast.Assign):
            for target in n.targets:
                if isinstance(target, ast.Attribute) and target.attr in STUB_KEYWORDS:
                    stubbed.add(ast.unparse(target.value))
                elif _has_stub_keyword(n.value):
                    stubbed.add(ast.unparse(target))
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            stubbed.update(
                ast.unparse(i.optional_vars)
                for i in n.items
                if i.optional_vars and _has_stub_keyword(i.context_expr)
            )
    return stubbed


def has_called_stub(func):
    """11. stub asserted called -- the same mock gets a `return_value` or
    `side_effect` and is also checked with `assert_called*` or `.called`.
    `is_interaction_only` misses this mixed form (scan.md: stub asserted
    called)."""
    stubbed = _stubbed_receivers(func)
    return any(_interaction_check(n)[1] in stubbed for n in ast.walk(func))


PRIVATE_SMELL = "private-API access"
VACUOUS_SMELL = "vacuous loop assertion"


def _is_private_name(name):
    """`_x` or `__x`, not a dunder such as `__class__`."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def has_private_access(func):
    """12. private-API access -- `x._name` on a receiver other than `self` or
    `cls`. It reaches into what a caller cannot see, so an internal rename
    turns the test red though no behavior changed. Candidate only: a stdlib
    `sys._getframe` reads the same, and the judgment pass tells them apart."""
    return any(
        isinstance(n, ast.Attribute)
        and _is_private_name(n.attr)
        and not (isinstance(n.value, ast.Name) and n.value.id in ("self", "cls"))
        for n in ast.walk(func)
    )


def private_imports(tree):
    """Lines of `from mod import _name`: the import form of private-API access,
    which sits at module scope, outside every test function."""
    return [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        and any(_is_private_name(a.name) for a in n.names)
    ]


# Wrappers that pass their argument's contents through, so the iterable of
# `for i, x in enumerate(result)` is `result`. `range` and `len` are absent on
# purpose: they build numbers from nothing the code under test returned.
_PASS_THROUGH = frozenset(
    {"enumerate", "zip", "sorted", "reversed", "list", "tuple", "set", "iter"}
)
_VIEW_METHODS = frozenset({"items", "values", "keys"})


def _is_literal(node):
    return isinstance(node, (ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict))


def _is_output_call(call):
    """A call whose result is the code under test's: not a method on a literal
    (`[1, 2].copy()`) and not a call whose every argument is a literal
    (`sorted([1, 2])`)."""
    if isinstance(call.func, ast.Attribute) and _is_literal(call.func.value):
        return False
    return not (call.args and all(_is_literal(a) for a in call.args))


def _is_output_iterable(node, from_call):
    """Does iterating `node` walk something the code under test returned: a
    call's result, or a local name assigned from one (`from_call`)? A literal
    collection or a name the test never assigns (a module constant, a fixture)
    is a fixed input and is never empty by accident."""
    if isinstance(node, ast.Name):
        return node.id in from_call
    if isinstance(node, ast.Attribute):
        return _is_output_iterable(node.value, from_call)
    if not isinstance(node, ast.Call):
        return False
    name = _call_name(node)
    if name in _PASS_THROUGH and isinstance(node.func, ast.Name):
        return any(_is_output_iterable(a, from_call) for a in node.args)
    if name in _VIEW_METHODS and isinstance(node.func, ast.Attribute):
        return _is_output_iterable(node.func.value, from_call)
    return name not in ("range", "len") and _is_output_call(node)


def has_vacuous_loop_assertion(func):
    """13. vacuous loop assertion -- every assertion sits in the body of a
    `for` over what the code under test returned, so an empty result runs none
    of them and the test passes. Any assertion outside such a loop, a length or
    non-empty check included, clears it."""
    from_call = {
        t.id
        for n in ast.walk(func)
        if isinstance(n, ast.Assign)
        and any(
            isinstance(c, ast.Call) and _is_output_call(c) for c in ast.walk(n.value)
        )
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    inside = set()
    for loop in ast.walk(func):
        if isinstance(loop, (ast.For, ast.AsyncFor)) and _is_output_iterable(
            loop.iter, from_call
        ):
            inside.update(id(n) for stmt in loop.body for n in ast.walk(stmt))
    mechs = [
        m
        for m in _assertion_mechanisms(func)
        if not (isinstance(m, ast.Assert) and _is_trivial_assert(m))
    ]
    return bool(mechs) and all(id(m) in inside for m in mechs)


def is_empty_or_skipped(func):
    """5. empty/skipped test — pass-body, or @skip with no reason."""
    body = [
        n
        for n in func.body
        if not (
            isinstance(n, ast.Expr)
            and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)
        )
    ]
    if len(body) == 1 and isinstance(body[0], ast.Pass):
        return True
    for dec in func.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        attr = _name_of(target)
        if attr != "skip":
            continue
        if isinstance(dec, ast.Call):
            has_reason = bool(dec.args) or any(
                kw.arg == "reason" for kw in dec.keywords
            )
            if not has_reason:
                return True
        else:
            return True
    return False


LOST_DUPLICATE = "lost test (duplicate name)"
LOST_UNCOLLECTED = "lost test (uncollected class)"
BROAD_EXCEPTIONS = frozenset({"Exception", "BaseException"})


def has_dead_assertion_in_raises(func):
    """7. dead assertion — in a `with pytest.raises(...)` block, the first call
    is the one expected to raise, so every statement after the statement that
    holds it never runs and can never fail.

    ponytail: any statement after it counts, not only an `assert`, so the
    `with raises(E): setup(); target()` shape is a candidate too. The judgment
    pass tells a setup call that should sit outside the block from a target."""
    for node in ast.walk(func):
        if not isinstance(node, (ast.With, ast.AsyncWith)):
            continue
        if not any(_call_name(item.context_expr) == "raises" for item in node.items):
            continue
        for i, stmt in enumerate(node.body):
            if any(isinstance(n, ast.Call) for n in ast.walk(stmt)):
                if node.body[i + 1 :]:
                    return True
                break
    return False


def _expected_exception(call):
    """The exception argument of a `raises(...)` call, positional or by keyword."""
    if call.args:
        return call.args[0]
    return next(
        (kw.value for kw in call.keywords if kw.arg == "expected_exception"), None
    )


def has_broad_raises(func):
    """9. broad exception expectation — `raises(Exception)` with no `match=`."""
    for node in ast.walk(func):
        if (
            _call_name(node) == "raises"
            and _name_of(_expected_exception(node)) in BROAD_EXCEPTIONS
            and not any(kw.arg == "match" for kw in node.keywords)
        ):
            return True
    return False


def is_nonstrict_xfail(func, xfail_strict):
    """10. non-strict xfail — `@pytest.mark.xfail` on a test function or a class
    that is not strict. Without
    a `strict=` keyword the ini decides (`xfail_strict`); a literal `strict=`
    wins over it. A non-literal `strict=` is unknown, so it is not flagged."""
    for dec in func.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if (
            _name_of(target) != "xfail"
            or _name_of(getattr(target, "value", None)) != "mark"
        ):
            continue
        kws = dec.keywords if isinstance(dec, ast.Call) else []
        strict_kw = next((kw for kw in kws if kw.arg == "strict"), None)
        if strict_kw is None:
            strict = xfail_strict
        elif isinstance(strict_kw.value, ast.Constant):
            strict = bool(strict_kw.value.value)
        else:
            continue
        if not strict:
            return True
    return False


def lost_tests(tree):
    """8. lost test — yield `(lineno, smell)`. A name defined twice among one
    scope's direct statements loses all but its last definition; the shadowed
    ones are reported, in a unittest.TestCase class too. A `Test*` class with
    `__init__` and a test method is never collected; a TestCase is collected by
    unittest's rules, so it is exempt from that one."""
    all_classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    classes = [c for c in all_classes if not _is_unittest_testcase(c)]
    for body in [tree.body] + [c.body for c in all_classes]:
        by_name = {}
        for stmt in body:
            if isinstance(
                stmt, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and stmt.name.startswith("test_"):
                by_name.setdefault(stmt.name, []).append(stmt.lineno)
        for linenos in by_name.values():
            for lineno in linenos[:-1]:
                yield lineno, LOST_DUPLICATE
    for cls in classes:
        funcs = [
            n
            for n in cls.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if (
            cls.name.startswith("Test")
            and any(f.name == "__init__" for f in funcs)
            and any(f.name.startswith("test_") for f in funcs)
        ):
            yield cls.lineno, LOST_UNCOLLECTED


# pytest 9 renamed `xfail_strict` to `strict_xfail` and keeps the old name as an
# alias; the umbrella `strict` option turns the strict family on together.

DETECTORS = [
    ("assertion-free test", is_assertion_free),
    ("tautology", is_tautology),
    ("mock-the-world", is_mock_the_world),
    ("interaction-only assertion", is_interaction_only),
    ("empty/skipped test", is_empty_or_skipped),
    ("dead assertion in an expect-exception block", has_dead_assertion_in_raises),
    ("broad exception expectation", has_broad_raises),
    (STUB_SMELL, has_called_stub),
    (PRIVATE_SMELL, has_private_access),
    (VACUOUS_SMELL, has_vacuous_loop_assertion),
]
