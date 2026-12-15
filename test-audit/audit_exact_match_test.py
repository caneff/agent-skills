"""Tests for test-audit's exact-match smells: raises blocks, lost tests and xfail."""

import ast
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from audit import scan_path, xfail_strict_for
from audit_smells import (
    LOST_DUPLICATE,
    LOST_UNCOLLECTED,
    has_broad_raises,
    has_dead_assertion_in_raises,
    is_nonstrict_xfail,
    lost_tests,
)
from audit_test_support import func_from


@pytest.mark.parametrize(
    "source, expected",
    [
        # dead assertion in an expect-exception block: every statement after the
        # first call in the block never runs.
        (
            "def test_x():\n    with pytest.raises(ValueError):\n        parse('')\n        assert parse.calls == 1\n",
            True,
        ),
        (
            "def test_x():\n    with raises(ValueError) as e:\n        parse('')\n        x = 1\n",
            True,
        ),
        (
            "def test_x():\n    with pytest.raises(ValueError):\n        assert ready\n        parse('')\n",
            False,
        ),
        (
            "def test_x():\n    with pytest.raises(ValueError):\n        parse('')\n    assert after\n",
            False,
        ),
        (
            "def test_x():\n    with open(f):\n        parse('')\n        assert after\n",
            False,
        ),
    ],
)
def test_has_dead_assertion_in_raises(source, expected):
    assert has_dead_assertion_in_raises(func_from(source)) is expected


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            "def test_a():\n    assert 1\n\ndef test_a():\n    assert 2\n",
            [(1, LOST_DUPLICATE)],
        ),
        (
            "class TestA:\n    def test_a(self):\n        assert 1\n    def test_a(self):\n        assert 2\n",
            [(2, LOST_DUPLICATE)],
        ),
        (
            "def test_a():\n    assert 1\ndef test_a():\n    assert 2\ndef test_a():\n    assert 3\n",
            [
                (1, LOST_DUPLICATE),
                (3, LOST_DUPLICATE),
            ],
        ),
        # the same name in two scopes, or behind a branch, replaces nothing
        (
            "def test_a():\n    assert 1\nclass TestA:\n    def test_a(self):\n        assert 2\n",
            [],
        ),
        (
            "if X:\n    def test_a():\n        assert 1\nelse:\n    def test_a():\n        assert 2\n",
            [],
        ),
        ("def helper():\n    pass\ndef helper():\n    pass\n", []),
        (
            "class TestA:\n    def __init__(self):\n        pass\n    def test_a(self):\n        assert 1\n",
            [(1, LOST_UNCOLLECTED)],
        ),
        ("class TestA:\n    def test_a(self):\n        assert 1\n", []),
        (
            "class Helper:\n    def __init__(self):\n        pass\n    def test_a(self):\n        assert 1\n",
            [],
        ),
        (
            "class TestA:\n    def __init__(self):\n        pass\n    def helper(self):\n        pass\n",
            [],
        ),
        # a TestCase still loses a shadowed method, though it is exempt from the __init__ rule
        (
            "class TestA(unittest.TestCase):\n    def test_a(self):\n        pass\n    def test_a(self):\n        pass\n",
            [(2, LOST_DUPLICATE)],
        ),
        (
            "class TestA(unittest.TestCase):\n    def __init__(self):\n        pass\n    def test_a(self):\n        assert 1\n",
            [],
        ),
    ],
)
def test_lost_tests(source, expected):
    assert list(lost_tests(ast.parse(source))) == expected


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            "def test_x():\n    with pytest.raises(Exception):\n        parse('')\n",
            True,
        ),
        (
            "def test_x():\n    with raises(BaseException) as e:\n        parse('')\n",
            True,
        ),
        (
            "def test_x():\n    with pytest.raises(Exception, match='empty'):\n        parse('')\n",
            False,
        ),
        (
            "def test_x():\n    with pytest.raises(ValueError):\n        parse('')\n",
            False,
        ),
        (
            "def test_x():\n    with pytest.raises(expected_exception=Exception):\n        parse('')\n",
            True,
        ),
    ],
)
def test_has_broad_raises(source, expected):
    assert has_broad_raises(func_from(source)) is expected


@pytest.mark.parametrize(
    "decorators, strict, expected",
    [
        ("@pytest.mark.xfail\n", False, True),
        ("@pytest.mark.xfail(reason='bug')\n", False, True),
        ("@pytest.mark.xfail(strict=False)\n", False, True),
        ("@mark.xfail\n", False, True),
        ("@pytest.mark.xfail(strict=True)\n", False, False),
        ("@pytest.mark.xfail\n", True, False),
        ("@pytest.mark.xfail(strict=False)\n", True, True),
        ("@pytest.mark.xfail(strict=STRICT)\n", False, False),
        ("@pytest.mark.skip\n", False, False),
        ("@pytest.mark.parametrize('a', [1])\n", False, False),
    ],
)
def test_is_nonstrict_xfail(decorators, strict, expected):
    func = func_from(decorators + "def test_x():\n    assert 1\n")
    assert is_nonstrict_xfail(func, strict) is expected


def test_is_nonstrict_xfail_class_mark_covers_every_method():
    assert is_nonstrict_xfail(
        ast.parse("@pytest.mark.xfail\nclass TestA:\n    pass\n").body[0], False
    )
    assert not is_nonstrict_xfail(
        ast.parse("@pytest.mark.xfail(strict=True)\nclass TestA:\n    pass\n").body[0],
        False,
    )


def test_xfail_strict_for_searches_from_a_symlinked_file_s_own_project(tmp_path):
    """the config search starts where the file is linked, not at its target"""
    own = tmp_path / "own"
    (own / ".git").mkdir(parents=True)
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    (other / "pytest.ini").write_text("[pytest]\nxfail_strict = true\n")
    target = other / "test_x.py"
    target.write_text("")
    link = own / "test_x.py"
    link.symlink_to(target)
    assert xfail_strict_for(link) is False


def test_xfail_strict_for_reads_the_nearest_pytest_config():
    """the ini decides when the marker is silent"""
    tmp = tempfile.mkdtemp()
    try:

        def _ini_case(name, files):
            case = Path(tmp, name)
            Path(case, ".git").mkdir(parents=True)
            Path(case, "pkg").mkdir(parents=True)
            for fname, text in files.items():
                with Path(case, fname).open("w", encoding="utf-8") as f:
                    f.write(text)
            return xfail_strict_for(Path(case, "pkg", "test_x.py"))

        assert _ini_case("none", {}) is False
        assert (
            _ini_case("ini", {"pytest.ini": "[pytest]\nxfail_strict = true\n"}) is True
        )
        assert (
            _ini_case("ini-false", {"pytest.ini": "[pytest]\nxfail_strict = false\n"})
            is False
        )
        assert (
            _ini_case("ini-new-name", {"pytest.ini": "[pytest]\nstrict_xfail = 1\n"})
            is True
        )
        assert (
            _ini_case("umbrella", {"pytest.ini": "[pytest]\nstrict = true\n"}) is True
        )
        assert (
            _ini_case(
                "umbrella-off",
                {"pytest.ini": "[pytest]\nstrict = true\nxfail_strict = false\n"},
            )
            is False
        )
        assert (
            _ini_case(
                "pyproject",
                {"pyproject.toml": "[tool.pytest.ini_options]\nxfail_strict = true\n"},
            )
            is True
        )
        assert (
            _ini_case(
                "pyproject-native",
                {"pyproject.toml": "[tool.pytest]\nstrict_xfail = true\n"},
            )
            is True
        )
        assert (
            _ini_case("pytest-toml", {"pytest.toml": "[pytest]\nstrict_xfail = true\n"})
            is True
        )
        assert _ini_case("tox", {"tox.ini": "[pytest]\nxfail_strict = true\n"}) is True
        assert (
            _ini_case("setup-cfg", {"setup.cfg": "[tool:pytest]\nxfail_strict = yes\n"})
            is True
        )
        # a pyproject with no pytest table does not configure pytest, so the
        # next file up the precedence list decides
        assert (
            _ini_case(
                "pyproject-no-table",
                {
                    "pyproject.toml": "[project]\nname = 'x'\n",
                    "tox.ini": "[pytest]\nxfail_strict = true\n",
                },
            )
            is True
        )
        # an unreadable config is not a strict one: the marker is flagged
        assert (
            _ini_case("broken", {"pytest.ini": "[pytest\nxfail_strict = true\n"})
            is False
        )
        assert (
            _ini_case("broken-toml", {"pyproject.toml": "[tool.pytest.ini_options\n"})
            is False
        )
        # a config that parses but has the wrong shape is unreadable too, not a crash
        assert (
            _ini_case("wrong-shape", {"pyproject.toml": "[tool]\npytest = 'x'\n"})
            is False
        )
        # an unreadable config stops the walk: the strict file above it must not decide
        case = Path(tmp, "broken-sub")
        Path(case, ".git").mkdir(parents=True)
        Path(case, "sub").mkdir(parents=True)
        with Path(case, "tox.ini").open("w", encoding="utf-8") as f:
            f.write("[pytest]\nxfail_strict = true\n")
        with Path(case, "sub", "setup.cfg").open("w", encoding="utf-8") as f:
            f.write("[tool:pytest]\n")
        assert xfail_strict_for(Path(case, "sub", "test_x.py")) is False
        if os.geteuid() != 0:
            Path(case, "sub", "setup.cfg").chmod(0o000)
            try:
                assert xfail_strict_for(Path(case, "sub", "test_x.py")) is False
            finally:
                Path(case, "sub", "setup.cfg").chmod(0o644)
        # the walk stops at the repo root: a strict config above it is not this project's
        outer = Path(tmp, "outer")
        Path(outer, "repo", ".git").mkdir(parents=True)
        with Path(outer, "pytest.ini").open("w", encoding="utf-8") as f:
            f.write("[pytest]\nxfail_strict = true\n")
        assert xfail_strict_for(Path(outer, "repo", "test_x.py")) is False
    finally:
        shutil.rmtree(tmp)


def test_scan_path_wires_in_the_exact_match_smells():
    """the four are wired into scanning, the xfail one reading the ini beside it"""
    tmp = tempfile.mkdtemp()
    try:
        Path(tmp, ".git").mkdir(parents=True)
        with Path(tmp, "test_exact.py").open("w", encoding="utf-8") as f:
            f.write(
                "import pytest\n"
                "@pytest.mark.xfail\n"
                "def test_a():\n    with pytest.raises(Exception):\n        run()\n        assert 1\n"
                "def test_b():\n    assert 1\n"
                "def test_b():\n    assert 2\n"
                "class TestC:\n    def __init__(self):\n        pass\n    def test_c(self):\n        assert 1\n"
            )
        found = sorted((line, smell) for _, line, smell in scan_path(tmp))
        assert found == [
            (3, "broad exception expectation"),
            (3, "dead assertion in an expect-exception block"),
            (3, "non-strict xfail"),
            (7, LOST_DUPLICATE),
            (11, LOST_UNCOLLECTED),
        ], found
        with Path(tmp, "pytest.ini").open("w", encoding="utf-8") as f:
            f.write("[pytest]\nxfail_strict = true\n")
        assert "non-strict xfail" not in [smell for _, _, smell in scan_path(tmp)]
    finally:
        shutil.rmtree(tmp)
