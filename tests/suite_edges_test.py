"""The edge finder behind `tests/all.sh --changed` (#1955): what is an edge,
which file it reaches, and what each changed path selects. The shell-side
fail-closed cases (no answer, no verdict) are in changed.test.sh."""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "suite_edges", str(Path(__file__).parent / "suite-edges.py")
)
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)


def scan_tree(tmp_path, monkeypatch, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.chdir(tmp_path)
    tracked = sorted(files)
    return tracked, *se.scan(tracked)


def targets(edges, src):
    return sorted(edges.get(src, {}))


def test_a_comment_a_docstring_and_a_commit_message_name_nothing(tmp_path, monkeypatch):
    _tracked, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "b/c.py": '# sys.path "../a/x.txt"\n',
            "b/d.py": '"""sys.path "../a/x.txt" """\nx = 1\n',
            "b/e.py": 'git("commit", "-qm", "sys.path ../a/x.txt")\n',
            "b/f.sh": "echo hi # source ../a/x.txt\n",
        },
    )
    assert edges == {}


def test_a_reference_reaches_the_named_file_not_the_directory(tmp_path, monkeypatch):
    _tracked, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "a/y.txt": "y",
            "b/c.py": 'P = os.path.join(HERE, "..", "a", "x.txt")\n',
            "b/d.sh": 'cat "$here/../a/y.txt"\n',
        },
    )
    assert targets(edges, "b/c.py") == ["a/x.txt"]
    assert targets(edges, "b/d.sh") == ["a/y.txt"]


def test_a_bare_directory_reaches_every_file_in_it(tmp_path, monkeypatch):
    _, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "a/y.txt": "y",
            "b/c.py": 'P = os.path.join(HERE, "..", "a")\n',
        },
    )
    assert targets(edges, "b/c.py") == ["a/x.txt", "a/y.txt"]


def test_a_path_that_names_nothing_tracked_is_no_edge(tmp_path, monkeypatch):
    _, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "b/c.py": 'P = os.path.join(HERE, "..", "a", "made-at-runtime.txt")\n',
        },
    )
    assert edges == {}


def test_a_sys_path_directory_is_reached_through_what_is_imported(
    tmp_path, monkeypatch
):
    _, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "common/used.py": "",
            "common/unused.py": "",
            "b/c.py": 'import used\nsys.path.insert(0, os.path.join(HERE, "..", "common"))\n',
        },
    )
    assert targets(edges, "b/c.py") == ["common/used.py"]


PYTEST_PATH = '[tool.pytest.ini_options]\npythonpath = ["common"]\n'


@pytest.mark.parametrize("importer", ["b/c_test.py", "b/conftest.py"])
def test_a_change_under_a_pytest_pythonpath_folder_selects_its_test_importers(
    tmp_path, monkeypatch, importer
):
    """#2848: with no `sys.path` line in the test, the `pythonpath` setting is
    the only thing that can carry the edge."""
    files = {
        "pyproject.toml": PYTEST_PATH,
        "common/used.py": "",
        "common/pkg/__init__.py": "",
        importer: "import used\nimport pkg\n",
        "b/tool.py": "import used\n",
    }
    tracked, edges, reach = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, importer) == ["common/pkg/__init__.py", "common/used.py"], (
        "no edge from the pytest pythonpath setting"
    )
    assert targets(edges, "b/tool.py") == [], "the setting reaches only test files"
    _, dirs, _ = se.select(["common/used.py"], {"b", "common"}, tracked, edges, reach)
    assert dirs == ["b", "common"], "a narrowed run would skip the importing suite"


def test_a_string_pythonpath_splits_and_a_dot_is_the_repo_root(tmp_path, monkeypatch):
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = "common ."\n',
        "common/used.py": "",
        "atroot.py": "",
        "b/c_test.py": "import used\nimport atroot\n",
    }
    _, edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "b/c_test.py") == ["atroot.py", "common/used.py"]


@pytest.mark.parametrize(
    "setting",
    ["pythonpath = [", "[tool.pytest.ini_options]\npythonpath = 3\n"],
)
def test_an_unreadable_pythonpath_setting_is_no_answer(tmp_path, monkeypatch, setting):
    with pytest.raises(se.ScanError, match=r"pyproject\.toml"):
        scan_tree(tmp_path, monkeypatch, {"pyproject.toml": setting})


def test_a_module_loaded_from_another_directory_reaches_the_file_it_names_beside_it(
    tmp_path, monkeypatch
):
    _, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/helper.py": 'DATA = "x.txt"\n',
            "a/x.txt": "x",
            "a/unrelated.txt": "u",
            "b/c.py": 'import helper\nsys.path.insert(0, os.path.join(HERE, "..", "a"))\n',
        },
    )
    assert targets(edges, "a/helper.py") == ["a/x.txt"]
    assert targets(edges, "b/c.py") == ["a/helper.py"]


def test_a_line_that_makes_a_directory_keeps_the_files_it_names(tmp_path, monkeypatch):
    _, edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "b/c.py": 'os.makedirs(os.path.join(HERE, "..", "a"))\nP = os.path.join(HERE, "..", "a", "x.txt"); os.mkdir(P)\n',
        },
    )
    assert targets(edges, "b/c.py") == ["a/x.txt"]


def dirs_for(tmp_path, monkeypatch, files, changed, suite_dirs):
    tracked, edges, reach = scan_tree(tmp_path, monkeypatch, files)
    return se.select(changed, set(suite_dirs), tracked, edges, reach)


CHAIN = {
    "a/x.txt": "x",
    "a/other.txt": "o",
    "b/lib.py": 'P = os.path.join(HERE, "..", "a", "x.txt")\n',
    "d/lib.py": 'P = os.path.join(HERE, "..", "b", "lib.py")\n',
    "c/note.md": "n",
}


def test_edges_chain_by_file(tmp_path, monkeypatch):
    verdict, dirs, _ = dirs_for(tmp_path, monkeypatch, CHAIN, ["a/x.txt"], "abd")
    assert (verdict, dirs) == ("dirs", ["a", "b", "d"])


def test_a_change_to_another_file_of_the_directory_does_not_chain(
    tmp_path, monkeypatch
):
    verdict, dirs, _ = dirs_for(tmp_path, monkeypatch, CHAIN, ["a/other.txt"], "abd")
    assert (verdict, dirs) == ("dirs", ["a"])


@pytest.mark.parametrize(
    "changed, why",
    [
        (["tests/all.sh"], "tests/all.sh itself changed"),
        (["tests/suite-edges.py"], "tests/suite-edges.py itself changed"),
        (["README.md"], "repo root"),
        (["a/pic.png"], "does not know"),
        (["a/Makefile"], "does not know"),
        (["c/tool.py"], "holds no suite"),
    ],
)
def test_what_the_selector_cannot_place_runs_the_full_seam(
    tmp_path, monkeypatch, changed, why
):
    verdict, _, notes = dirs_for(tmp_path, monkeypatch, CHAIN, changed, "abd")
    assert verdict == "full"
    assert why in notes[0]


def test_markdown_only_in_a_directory_with_no_suites_is_prose_mode(
    tmp_path, monkeypatch
):
    assert dirs_for(tmp_path, monkeypatch, CHAIN, ["c/note.md"], "abd")[:2] == (
        "prose",
        [],
    )


def test_markdown_beside_a_suite_directory_change_is_an_ordinary_run(
    tmp_path, monkeypatch
):
    assert dirs_for(tmp_path, monkeypatch, CHAIN, ["c/note.md", "a/other.txt"], "abd")[
        :2
    ] == ("dirs", ["a"])


def test_an_empty_diff_is_an_empty_dirs_verdict_not_a_missing_one(
    tmp_path, monkeypatch
):
    assert dirs_for(tmp_path, monkeypatch, CHAIN, [], "abd")[:2] == ("dirs", [])


def test_a_deleted_path_runs_the_files_that_reach_its_directory(tmp_path, monkeypatch):
    verdict, dirs, _ = dirs_for(tmp_path, monkeypatch, CHAIN, ["a/gone.txt"], "abd")
    assert (verdict, dirs) == ("dirs", ["a", "b", "d"])
