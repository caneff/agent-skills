"""Tests for test-audit's per-function pytest detectors.

One test per detector, parametrized over its positive and negative snippets,
so a failure names the detector and the row instead of hiding behind the first
bad assert of one long function (#1743). These were `audit.py`'s `_selfcheck`.
The detectors' other suites are `audit_exact_match_test.py`,
`audit_gate_test.py` and `audit_prose_test.py`.
"""

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from audit_smells import (
    has_called_stub,
    has_private_access,
    has_vacuous_loop_assertion,
    is_assertion_free,
    is_empty_or_skipped,
    is_interaction_only,
    is_mock_the_world,
    is_tautology,
    private_imports,
    walk_test_functions,
)
from audit_test_support import func_from


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    x = compute()\n", True),
        ("def test_x():\n    x = compute()\n    assert x is not None\n", True),
        ("def test_x():\n    x = compute()\n    assert x == 5\n", False),
        # a private helper is still a delegated assertion: `_assert_*` is the
        # module-local convention for one, so the leading underscores are stripped
        # before the prefix test.
        ("def test_x():\n    _assert_foo(compute())\n", False),
        ("def test_x():\n    _check_foo(compute())\n", True),
    ],
)
def test_is_assertion_free(source, expected):
    assert is_assertion_free(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    x = compute()\n    assert x == x\n", True),
        ("def test_x():\n    x = compute()\n    assert x == 5\n", False),
    ],
)
def test_is_tautology(source, expected):
    assert is_tautology(func_from(source)) is expected


def test_unittest_testcase_is_not_collected_as_pytest():
    """unittest.TestCase methods are a different framework, not pytest:
    skipped, not silently treated as pytest."""
    unittest_tree = ast.parse(
        "class FooTest(unittest.TestCase):\n    def test_x(self):\n        pass\n"
    )
    assert list(walk_test_functions(unittest_tree)) == []


def test_pytest_class_methods_are_collected():
    pytest_class_tree = ast.parse(
        "class TestFoo:\n    def test_x(self):\n        assert 1 == 1\n"
    )
    assert len(list(walk_test_functions(pytest_class_tree))) == 1


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            "@patch('mod.a')\n"
            "@patch('mod.b')\n"
            "def test_x(a, b):\n"
            "    m1 = MagicMock()\n"
            "    m2 = MagicMock()\n"
            "    result = subject.run()\n",
            True,
        ),
        (
            "def test_x():\n"
            "    m = Mock()\n"
            "    result = subject.compute(1, 2)\n"
            "    assert result == 3\n",
            False,
        ),
        # the same underscore stripping decides the real-call count here: three
        # mocks against three `_assert_*` helpers only reads as mock-the-world
        # while the helpers are not counted as real calls.
        (
            "def test_x():\n"
            "    m1 = MagicMock()\n"
            "    m2 = MagicMock()\n"
            "    m3 = MagicMock()\n"
            "    _assert_a(m1)\n"
            "    _assert_b(m2)\n"
            "    _assert_c(m3)\n",
            True,
        ),
    ],
)
def test_is_mock_the_world(source, expected):
    assert is_mock_the_world(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            "def test_x():\n    mock_obj.run()\n    mock_obj.assert_called_once()\n",
            True,
        ),
        (
            "def test_x():\n    result = subject.run()\n    assert result == 'ok'\n",
            False,
        ),
        # the private-helper spelling reaches this detector too: without it a
        # spy-only test escapes both assertion-free and interaction-only.
        (
            "def test_x():\n    mock_obj.run()\n    _assert_called_once(mock_obj)\n",
            True,
        ),
    ],
)
def test_is_interaction_only(source, expected):
    assert is_interaction_only(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    pass\n", True),
        ("@pytest.mark.skip\ndef test_x():\n    assert True\n", True),
        ("@pytest.mark.skip(reason='flaky')\ndef test_x():\n    assert True\n", False),
        ("def test_x():\n    x = compute()\n    assert x == 5\n", False),
    ],
)
def test_is_empty_or_skipped(source, expected):
    assert is_empty_or_skipped(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        # stub asserted called: the stubbed receiver must be the one checked
        (
            "def test_x():\n    m.get.return_value = 1\n    assert f(m) == 1\n    m.get.assert_called_once()\n",
            True,
        ),
        (
            "def test_x():\n    m = Mock(side_effect=[1])\n    assert f(m) == 1\n    assert m.called\n",
            True,
        ),
        (
            "def test_x():\n    m.get.return_value = 1\n    assert f(m) == 1\n    m.put.assert_called_once()\n",
            False,
        ),
        ("def test_x():\n    m.get.return_value = 1\n    assert f(m) == 1\n", False),
        (
            "def test_x():\n    m = Mock()\n    assert f(m) == 1\n    m.assert_called_once()\n",
            False,
        ),
        (
            "def test_x():\n    with patch.object(r, 'get', return_value=1) as g:\n        assert f(r) == 1\n    g.assert_called_once()\n",
            True,
        ),
        (
            "@patch('m.put')\n@patch('m.get', return_value=1)\ndef test_x(get, put):\n    assert f() == 1\n    get.assert_called_once()\n",
            True,
        ),
        (
            "@patch('m.put')\n@patch('m.get', return_value=1)\ndef test_x(get, put):\n    assert f() == 1\n    put.assert_called_once()\n",
            False,
        ),
    ],
)
def test_has_called_stub(source, expected):
    assert has_called_stub(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    assert c._store == 1\n", True),
        ("def test_x():\n    assert self.obj._store == 1\n", True),
        ("def test_x():\n    assert self._store == c.__class__\n", False),
    ],
)
def test_has_private_access(source, expected):
    assert has_private_access(func_from(source)) is expected


def test_private_imports_flags_underscore_names_only():
    assert private_imports(
        ast.parse("from m import _a\nfrom m import b\nimport _c\nfrom m import __v__\n")
    ) == [1]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    r = f()\n    for i in r:\n        assert i > 0\n", True),
        (
            "def test_x():\n    for i in enumerate(f().items()):\n        assert i\n",
            True,
        ),
        (
            "def test_x():\n    r = f()\n    assert r\n    for i in r:\n        assert i > 0\n",
            False,
        ),
        ("def test_x():\n    for i in range(3):\n        assert f(i) > 0\n", False),
        ("def test_x():\n    for i in CASES:\n        assert f(i) > 0\n", False),
        ("def test_x():\n    r = f()\n    for i in r:\n        pass\n", False),
        # a call over literals is a fixed input, not the code's output
        (
            "def test_x():\n    for i in sorted([1, 2]):\n        assert f(i) > 0\n",
            False,
        ),
        (
            "def test_x():\n    e = sorted([1, 2])\n    for i in e:\n        assert f(i) > 0\n",
            False,
        ),
        (
            "def test_x():\n    for i in [1, 2].copy():\n        assert f(i) > 0\n",
            False,
        ),
    ],
)
def test_has_vacuous_loop_assertion(source, expected):
    assert has_vacuous_loop_assertion(func_from(source)) is expected
