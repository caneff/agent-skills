"""Tests for the `python imports` directive: which imports are include edges."""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import warnings

import closure as C
import pytest
import repo_scan
from closure_testlib import (  # noqa: F401  (fixtures are requested by name)
    candidate,
    repo,
    restore_permissions,
)

PY_ROOT = (
    "## Include closure\n\n- **Directive**: `python imports`\n"
    "- **Paths**: repo-root\n- **Generator**: `none`\n"
)
PY_FILE = PY_ROOT.replace("repo-root", "relative to the including file")


@pytest.fixture
def py_closure(repo):
    def resolve(files, target="codec.py", agents=PY_ROOT):
        return C.resolve_closure(repo(files, agents=agents), [target])

    return resolve


def test_the_directive_is_matched_whatever_its_case_and_spacing(repo):
    text = "## Include closure\n- **Directive**: `Python   Imports`\n"
    got = C.resolve_closure(
        repo({"codec.py": "x\n", "a.py": "import codec\n"}, agents=text), ["codec.py"]
    )
    assert got == {"codec.py", "a.py"}, got


def test_each_import_form_is_an_edge_to_the_module_file(py_closure):
    forms = {
        "a.py": "import codec\n",
        "b.py": "import codec as c\n",
        "c.py": "import os, codec\n",
        "d.py": "from codec import encode\n",
        "e.py": "def f():\n    import codec\n",
    }
    got = py_closure({"codec.py": "x = 1\n", **forms, "none.py": "import os\n"})
    assert got == {"codec.py", *forms}, got


def test_a_dotted_import_follows_the_path_and_a_package_is_init(py_closure):
    files = {
        "pkg/__init__.py": "",
        "pkg/sub.py": "x = 1\n",
        "a.py": "import pkg.sub\n",
        "b.py": "from pkg import thing\n",
        "c.py": "from pkg.sub import y\n",
    }
    assert py_closure(files, "pkg/sub.py") == {"pkg/sub.py", "a.py", "c.py"}
    assert py_closure(files, "pkg/__init__.py") == {"pkg/__init__.py", "b.py"}


def test_a_from_import_of_a_submodule_is_an_edge_to_that_file(py_closure):
    files = {
        "pkg/__init__.py": "",
        "pkg/sub.py": "x = 1\n",
        "a.py": "from pkg import sub\n",
    }
    assert py_closure(files, "pkg/sub.py") == {"pkg/sub.py", "a.py"}


def test_a_name_with_no_tracked_file_drops_out(py_closure):
    got = py_closure(
        {"codec.py": "x\n", "a.py": "import json, numpy\nimport os.path\n"}
    )
    assert got == {"codec.py"}, got


def test_a_relative_import_is_out_of_scope(py_closure):
    got = py_closure(
        {
            "codec.py": "x\n",
            "a.py": "from . import codec\n",
            "b.py": "from .codec import x\n",
        }
    )
    assert got == {"codec.py"}, got


def test_a_valid_file_with_a_parse_warning_is_read_without_noise(repo):
    root = repo(
        {"codec.py": "x\n", "a.py": 'import codec\ns = "\\d"\n'}, agents=PY_ROOT
    )
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("error")
        got = C.resolve_closure(root, ["codec.py"])
    assert got == {"codec.py", "a.py"} and not seen, (got, seen)


def test_a_python_file_that_is_not_text_fails_the_resolve_by_name(repo):
    root = repo({"codec.py": "x\n", "nul.py": "import codec\0\n"}, agents=PY_ROOT)
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["codec.py"])
    assert "nul.py" in str(exc.value), exc.value


def test_an_import_in_a_string_or_comment_is_not_an_edge(py_closure):
    src = '# import codec\ns = "import codec"\n'
    assert py_closure({"codec.py": "x\n", "a.py": src}) == {"codec.py"}


def test_paths_repo_root_resolves_from_the_root_not_the_includer(py_closure):
    files = {"codec.py": "x\n", "puzzles/p/build.py": "import codec\n"}
    assert py_closure(files) == {"codec.py", "puzzles/p/build.py"}
    assert py_closure(files, agents=PY_FILE) == {"codec.py"}


def test_paths_file_relative_resolves_against_the_includers_directory(py_closure):
    files = {"puzzles/p/helper.py": "x\n", "puzzles/p/build.py": "import helper\n"}
    got = py_closure(files, "puzzles/p/helper.py", agents=PY_FILE)
    assert got == {"puzzles/p/helper.py", "puzzles/p/build.py"}, got
    assert py_closure(files, "puzzles/p/helper.py") == {"puzzles/p/helper.py"}


def test_only_python_files_are_read_for_imports(py_closure):
    got = py_closure({"codec.py": "x\n", "notes.md": "import codec\n"})
    assert got == {"codec.py"}, got


def test_a_python_file_that_does_not_parse_fails_the_resolve_by_name(repo):
    root = repo({"codec.py": "x\n", "bad.py": "def (:\n"}, agents=PY_ROOT)
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["codec.py"])
    assert "bad.py" in str(exc.value), exc.value


def test_python_imports_give_each_clump_the_importers_of_its_target(repo):
    files = {
        "codec.py": "x\n",
        "toolkit.py": "y\n",
        "one.py": "import codec\n",
        "two.py": "from toolkit import y\n",
    }
    got = C.clumps(
        repo(files, agents=PY_ROOT),
        [candidate(1, "codec.py"), candidate(2, "toolkit.py")],
    )
    assert [c["closure"] for c in got["clumps"]] == [
        ["codec.py", "one.py"],
        ["toolkit.py", "two.py"],
    ], got


# `sys.path` inserts (#1981): a skill's script puts a sibling directory on the
# path and imports a helper from it, so the module name resolves against that
# directory and against neither the repo root nor the importing file's own.
AGENT_SKILLS = (
    "## Include closure\n\n- **Directive**: `python imports`\n"
    "- **Paths**: relative to the including file\n"
)
SKILLS_SHAPED = {
    "common/helper.py": "X = 1\n",
    "other/unrelated.py": "Y = 1\n",
    "implement/tool.py": (
        "import os, sys\n"
        "sys.path.insert(0, os.path.join(os.path.dirname("
        'os.path.abspath(__file__)), "..", "common"))\n'
        "import helper\n"
    ),
    "implement/tool_test.py": (
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent"
        ' / "common"))\nimport helper\n'
    ),
    "implement/third.py": (
        "import os, sys\nHERE = os.path.dirname(os.path.abspath(__file__))\n"
        'sys.path.append(os.path.join(HERE, "..", "common"))\n'
        "from helper import X\n"
    ),
    "implement/bare.py": "import helper\n",
}


def test_a_helper_imported_through_a_sys_path_insert_is_in_the_closure(py_closure):
    got = py_closure(SKILLS_SHAPED, "common/helper.py", agents=AGENT_SKILLS)
    assert got == {
        "common/helper.py",
        "implement/tool.py",
        "implement/tool_test.py",
        "implement/third.py",
    }, got


def test_an_unparsable_file_under_a_fixtures_directory_is_skipped(py_closure):
    # tests/fixtures/ holds deliberately broken files (#1981); their imports
    # reach no real code, so they must not fail every resolve.
    files = {
        "codec.py": "x\n",
        "a.py": "import codec\n",
        "tests/fixtures/x/broken.py": "def f(:\n    pass\n",
    }
    assert py_closure(files) == {"codec.py", "a.py"}


def test_an_unparsable_file_elsewhere_still_fails_the_resolve(py_closure):
    with pytest.raises(repo_scan.ClosureError) as exc:
        py_closure({"codec.py": "x\n", "tools/broken.py": "def f(:\n"})
    assert "tools/broken.py" in str(exc.value), exc.value


def test_an_os_pardir_insert_is_read_as_the_parent(py_closure):
    files = {
        "common/helper.py": "X = 1\n",
        "implement/tool.py": (
            "import os, sys\nsys.path.insert(0, os.path.join("
            'os.path.dirname(__file__), os.pardir, "common"))\n'
            "import helper\n"
        ),
    }
    assert py_closure(files, "common/helper.py", agents=AGENT_SKILLS) == {
        "common/helper.py",
        "implement/tool.py",
    }


def test_a_parents_index_insert_is_read(py_closure):
    files = {
        "common/helper.py": "X = 1\n",
        "a/b/tool.py": (
            "import sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve()"
            '.parents[2] / "common"))\nimport helper\n'
        ),
    }
    assert py_closure(files, "common/helper.py", agents=AGENT_SKILLS) == {
        "common/helper.py",
        "a/b/tool.py",
    }


def test_a_parsable_fixture_keeps_its_edges(py_closure):
    files = {
        "tests/fixtures/x/sample.py": "X = 1\n",
        "tests/fixtures/x/test_sample.py": "import sample\n",
    }
    assert py_closure(files, "tests/fixtures/x/sample.py", agents=AGENT_SKILLS) == {
        "tests/fixtures/x/sample.py",
        "tests/fixtures/x/test_sample.py",
    }


def test_a_pytest_pythonpath_folder_is_a_base_for_test_files(py_closure):
    # #2848: the test files carry no insert; pytest's own setting puts
    # common/ on the path, and only for what pytest runs.
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["common"]\n',
        "common/helper.py": "X = 1\n",
        "a/tool_test.py": "import helper\n",
        "a/conftest.py": "import helper\n",
        "a/tool.py": "import helper\n",
    }
    got = py_closure(files, "common/helper.py", agents=AGENT_SKILLS)
    assert got == {"common/helper.py", "a/tool_test.py", "a/conftest.py"}, got


def test_a_string_pythonpath_splits_and_a_dot_is_the_repo_root(py_closure):
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = "common ."\n',
        "common/helper.py": "X = 1\n",
        "atroot.py": "X = 1\n",
        "a/tool_test.py": "import helper\n",
        "a/root_test.py": "import atroot\n",
    }
    got = py_closure(files, "common/helper.py", agents=AGENT_SKILLS)
    assert got == {"common/helper.py", "a/tool_test.py"}, got
    got = py_closure(files, "atroot.py", agents=AGENT_SKILLS)
    assert got == {"atroot.py", "a/root_test.py"}, got


def test_an_unreadable_pythonpath_setting_fails_the_resolve(py_closure):
    with pytest.raises(repo_scan.ClosureError) as exc:
        py_closure({"codec.py": "x\n", "pyproject.toml": "pythonpath = [\n"})
    assert "pyproject.toml" in str(exc.value), exc.value
