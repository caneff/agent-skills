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


def scan_tree(tmp_path, monkeypatch, files, gone=()):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.chdir(tmp_path)
    return se.scan(sorted(files), gone)


def targets(edges, src):
    return sorted(edges.get(src, {}))


def test_a_comment_a_docstring_and_a_commit_message_name_nothing(tmp_path, monkeypatch):
    edges, _ = scan_tree(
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
    edges, _ = scan_tree(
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
    edges, _ = scan_tree(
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
    edges, _ = scan_tree(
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
    edges, _ = scan_tree(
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
        "b/c_test.py": "",
        importer: "import used\nimport pkg\n",
    }
    edges, unnamed = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, importer) == ["common/pkg/__init__.py", "common/used.py"], (
        "no edge from the pytest pythonpath setting"
    )
    suites = {"b/c_test.py", "common/used_test.py"}
    _, words, _ = se.select(["common/used.py"], suites, edges, unnamed)
    assert words == ["b/c_test.py", "common"], (
        "a narrowed run would skip the importing suite"
    )


def test_a_string_pythonpath_splits_and_a_dot_is_the_repo_root(tmp_path, monkeypatch):
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = "common ."\n',
        "common/used.py": "",
        "atroot.py": "",
        "b/c_test.py": "import used\nimport atroot\n",
    }
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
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
    edges, _ = scan_tree(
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


def test_a_name_reaches_every_file_so_called_under_its_top_directory(
    tmp_path, monkeypatch
):
    files = {
        "a/hooks/warn.sh": "",
        "b/warn.sh": "",
        "a/agy/hooks_test.py": 'run(HOOKS / "warn.sh")\n',
    }
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "a/agy/hooks_test.py") == ["a/hooks/warn.sh"]


def test_a_line_that_makes_a_directory_keeps_the_files_it_names(tmp_path, monkeypatch):
    edges, _ = scan_tree(
        tmp_path,
        monkeypatch,
        {
            "a/x.txt": "x",
            "b/c.py": 'os.makedirs(os.path.join(HERE, "..", "a"))\nP = os.path.join(HERE, "..", "a", "x.txt"); os.mkdir(P)\n',
        },
    )
    assert targets(edges, "b/c.py") == ["a/x.txt"]


def select(tmp_path, monkeypatch, files, changed):
    """`select()` over a tree whose suites are labelled as `tests/all.sh` labels
    them: a test file, a crate's `Cargo.toml`, a mod's folder."""
    mod = "/.claude-plugin/plugin.json"
    suites = {f for f in files if f.endswith(("_test.py", ".test.sh", "Cargo.toml"))}
    suites |= {f.removesuffix(mod) for f in files if f.endswith(mod)}
    gone = sorted(set(changed) - set(files))
    return se.select(changed, suites, *scan_tree(tmp_path, monkeypatch, files, gone))


CHAIN = {
    "a/x.txt": "x",
    "a/other.txt": "o",
    "a/a_test.py": "",
    "b/lib.py": 'P = os.path.join(HERE, "..", "a", "x.txt")\n',
    "b/lib_test.py": "import lib\n",
    "b/apart_test.py": "",
    "d/lib.py": 'P = os.path.join(HERE, "..", "b", "lib.py")\n',
    "d/lib_test.py": "import lib\n",
    "c/note.md": "n",
}


def test_edges_chain_by_file_to_the_suites_that_load_it_and_no_other(
    tmp_path, monkeypatch
):
    verdict, words, notes = select(tmp_path, monkeypatch, CHAIN, ["a/x.txt"])
    assert (verdict, words) == ("dirs", ["a", "b/lib_test.py", "d/lib_test.py"])
    assert notes == ["cross-directory edges widen a to: b (1), d (1)"]


def test_a_change_to_another_file_of_the_directory_does_not_chain(
    tmp_path, monkeypatch
):
    verdict, words, _ = select(tmp_path, monkeypatch, CHAIN, ["a/other.txt"])
    assert (verdict, words) == ("dirs", ["a"])


def test_a_reached_file_no_suite_is_seen_to_load_keeps_its_whole_directory(
    tmp_path, monkeypatch
):
    files = {**CHAIN, "d/lib_test.py": "", "d/apart_test.py": ""}
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/x.txt"])
    assert words == ["a", "b/lib_test.py", "d/apart_test.py", "d/lib_test.py"]


def test_a_suite_of_another_directory_does_not_stand_for_the_unseen_one(
    tmp_path, monkeypatch
):
    reads_all = 'P = os.path.join(HERE, "..", "d")\n'
    files = {**CHAIN, "d/lib_test.py": "", "e/e_test.py": reads_all}
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/x.txt"])
    assert words == ["a", "b/lib_test.py", "d/lib_test.py", "e/e_test.py"]


THROUGH = {
    "z/used.txt": "u",
    "z/z_test.py": "",
    "a/a_test.py": 'P = os.path.join(HERE, "..", "z", "used.txt")\n',
}


def test_the_closure_does_not_pass_through_a_suite_read_as_part_of_a_directory(
    tmp_path, monkeypatch
):
    """#3135: `b/b_test.py` reads all of `a/`, so it sees the text of
    `a/a_test.py`; a change to what that suite loads leaves the text alone."""
    files = {**THROUGH, "b/b_test.py": 'P = os.path.join(HERE, "..", "a")\n'}
    _, words, _ = select(tmp_path, monkeypatch, files, ["z/used.txt"])
    assert words == ["a/a_test.py", "z"]
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/a_test.py"])
    assert words == ["a", "b/b_test.py"], "the suite's own text changed"


def test_the_closure_passes_through_a_suite_another_file_names(tmp_path, monkeypatch):
    names = 'run(os.path.join(HERE, "..", "a", "a_test.py"))\n'
    files = {**THROUGH, "b/b_test.py": names}
    _, words, _ = select(tmp_path, monkeypatch, files, ["z/used.txt"])
    assert words == ["a/a_test.py", "b/b_test.py", "z"]


def test_the_closure_passes_through_a_file_that_is_no_suite(tmp_path, monkeypatch):
    """A tool read as part of a directory may be run from it."""
    files = {
        "z/used.txt": "u",
        "z/z_test.py": "",
        "a/tool.py": 'P = os.path.join(HERE, "..", "z", "used.txt")\n',
        "a/a_test.py": "import tool\n",
        "b/b_test.py": 'P = os.path.join(HERE, "..", "a")\n',
    }
    _, words, _ = select(tmp_path, monkeypatch, files, ["z/used.txt"])
    assert words == ["a/a_test.py", "b/b_test.py", "z"]


@pytest.mark.parametrize("order", [("whole", "name"), ("name", "whole")])
def test_naming_a_suite_wins_over_reading_its_directory_in_either_order(
    tmp_path, monkeypatch, order
):
    line = {
        "whole": 'D = os.path.join(HERE, "..", "a")\n',
        "name": 'run(os.path.join(HERE, "..", "a", "a_test.py"))\n',
    }
    gap = "x = 1\n" * 3
    files = {**THROUGH, "b/b_test.py": gap.join(line[o] for o in order)}
    _, words, _ = select(tmp_path, monkeypatch, files, ["z/used.txt"])
    assert words == ["a/a_test.py", "b/b_test.py", "z"]


def test_a_crate_and_a_mod_are_kept_when_a_file_under_them_is_reached(
    tmp_path, monkeypatch
):
    files = {
        "a/x.txt": "x",
        "a/a_test.py": "",
        "f/crate/Cargo.toml": "",
        "f/crate/src/main.rs": 'include_str!("../../../a/x.txt");\n',
        "f/mods/m/.claude-plugin/plugin.json": "{}",
        "f/mods/m/index.ts": 'read("../../../a/x.txt");\n',
        "f/mods/other/.claude-plugin/plugin.json": "{}",
    }
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/x.txt"])
    assert words == ["a", "f/crate/Cargo.toml", "f/mods/m"]


def test_a_conftest_reaches_the_tests_under_it(tmp_path, monkeypatch):
    files = {
        "a/x.txt": "x",
        "a/a_test.py": "",
        "b/conftest.py": 'P = os.path.join(HERE, "..", "a", "x.txt")\n',
        "b/deep/c_test.py": "",
        "b/plain.test.sh": "",
    }
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/x.txt"])
    assert words == ["a", "b/deep/c_test.py"]


def test_an_import_not_beside_its_importer_reaches_the_module_of_that_name(
    tmp_path, monkeypatch
):
    """The `sys.path` line that finds it may be in another file."""
    files = {
        "common/tool.py": "",
        "common/pkg/__init__.py": "",
        "b/one.py": "import tool\nimport pkg\n",
        "b/two.py": "from common import tool\n",
        "common/both.py": "",
        "c/three.py": "import both\n",
        "c/both.py": "",
    }
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "b/one.py") == ["common/pkg/__init__.py", "common/tool.py"]
    assert targets(edges, "b/two.py") == ["common/tool.py"]
    assert targets(edges, "c/three.py") == ["c/both.py"], "the one beside it wins"


@pytest.mark.parametrize(
    "line",
    [
        "from common import (\n    other,\n    tool,\n)\n",
        "import common.tool\n",
        "from common.tool import f\n",
    ],
)
def test_every_spelling_of_a_package_import_is_an_edge(tmp_path, monkeypatch, line):
    files = {"common/tool.py": "", "b/one.py": line}
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "b/one.py") == ["common/tool.py"]


@pytest.mark.parametrize(
    "code",
    [
        'python3 -c "\nimport lib\n"\n',
        "python3 -c 'import lib; lib.f()'\n",
        "python3 <<'E'\nimport json as j, lib\nE\n",
        "python3 <<'E'\nfrom lib import f\nE\n",
        "python3 -c 'from a import lib'\n",
    ],
)
def test_a_shell_suite_reaches_what_its_inline_python_imports(
    tmp_path, monkeypatch, code
):
    files = {"a/lib.py": "", "a/a.test.sh": code}
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "a/a.test.sh") == ["a/lib.py"]


def test_an_indexed_parents_path_is_an_edge_and_a_parents_argument_is_not(
    tmp_path, monkeypatch
):
    files = {
        "a/x.py": "",
        "b/up.py": 'G = Path(__name__).parents[2] / "a" / "x.py"\n',
        "b/made.py": 'made(tmp / "a" / "x.py", parents=True)\n',
    }
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "b/up.py") == ["a/x.py"]
    assert targets(edges, "b/made.py") == []


def test_a_quoted_root_variable_reaches_the_path_after_it(tmp_path, monkeypatch):
    files = {"a/x.md": "", "b/b.test.sh": 'docs=("$repo_root"/a/{x,y}.md)\n'}
    edges, _ = scan_tree(tmp_path, monkeypatch, files)
    assert targets(edges, "b/b.test.sh") == ["a/x.md"]


@pytest.mark.parametrize(
    "changed, why",
    [
        (["tests/all.sh"], "tests/all.sh itself changed"),
        (["tests/suite-edges.py"], "tests/suite-edges.py itself changed"),
        (["tests/edge_sources.py"], "tests/edge_sources.py itself changed"),
        (["tests/comment_only.py"], "tests/comment_only.py itself changed"),
        (["package-lock.json"], "repo root"),
        (["a/pic.png"], "does not know"),
        (["a/Makefile"], "does not know"),
    ],
)
def test_what_the_selector_cannot_place_runs_the_full_seam(
    tmp_path, monkeypatch, changed, why
):
    files = {**CHAIN, **dict.fromkeys(changed, "x")}
    verdict, _, notes = select(tmp_path, monkeypatch, files, changed)
    assert verdict == "full"
    assert why in notes[0]


def test_markdown_only_in_a_directory_with_no_suites_is_prose_mode(
    tmp_path, monkeypatch
):
    assert select(tmp_path, monkeypatch, CHAIN, ["c/note.md"])[:2] == ("prose", [])


@pytest.mark.parametrize("path", ["GLOSSARY.md", "AGENTS.md", ".audit-ignore.md"])
def test_root_markdown_alone_is_prose_mode(tmp_path, monkeypatch, path):
    files = {**CHAIN, path: "p"}
    assert select(tmp_path, monkeypatch, files, [path])[:2] == ("prose", [])


@pytest.mark.parametrize("path", ["c/tool.py", "c/pic.png", "c/LICENSE"])
def test_a_directory_with_no_suites_selects_what_reaches_the_file_alone(
    tmp_path, monkeypatch, path
):
    assert select(tmp_path, monkeypatch, CHAIN, [path])[:2] == ("wide", [])
    files = {**CHAIN, "b/apart_test.py": f'P = ROOT / "c" / "{path[2:]}"\n'}
    got = select(tmp_path, monkeypatch, files, [path])[:2]
    assert got == ("wide", ["b/apart_test.py"])


def test_markdown_beside_another_file_with_no_suites_keeps_the_prose_checks(
    tmp_path, monkeypatch
):
    changed = ["c/tool.py", "GLOSSARY.md"]
    assert select(tmp_path, monkeypatch, CHAIN, changed)[:2] == ("prose", [])


def test_prose_mode_keeps_the_suites_that_reach_the_markdown(tmp_path, monkeypatch):
    files = {**CHAIN, "b/apart_test.py": 'P = ROOT / "c" / "note.md"\n'}
    got = select(tmp_path, monkeypatch, files, ["c/note.md"])[:2]
    assert got == ("prose", ["b/apart_test.py"])


def test_markdown_beside_a_suite_directory_change_is_an_ordinary_run(
    tmp_path, monkeypatch
):
    changed = ["c/note.md", "a/other.txt"]
    assert select(tmp_path, monkeypatch, CHAIN, changed)[:2] == ("dirs", ["a"])


def test_an_empty_diff_is_an_empty_dirs_verdict_not_a_missing_one(
    tmp_path, monkeypatch
):
    assert select(tmp_path, monkeypatch, CHAIN, [])[:2] == ("dirs", [])


def test_a_deleted_path_runs_the_suites_that_still_name_it(tmp_path, monkeypatch):
    files = {f: text for f, text in CHAIN.items() if f != "a/x.txt"}
    verdict, words, _ = select(tmp_path, monkeypatch, files, ["a/x.txt"])
    assert (verdict, words) == ("dirs", ["a", "b/lib_test.py", "d/lib_test.py"])
    _, words, _ = select(tmp_path, monkeypatch, files, ["a/gone.txt"])
    assert words == ["a"]


def test_a_lane_script_keeps_the_suites_the_runner_starts_through_it(
    tmp_path, monkeypatch
):
    files = {
        "tests/lane-node.sh": "",
        "tests/lane-cargo.sh": "",
        "tests/t.test.sh": "",
        "b/crate/Cargo.toml": "",
        "b/b_test.py": "",
    }
    _, words, _ = select(tmp_path, monkeypatch, files, ["tests/lane-cargo.sh"])
    assert words == ["b/crate/Cargo.toml", "tests"]
    edges, _ = scan_tree(tmp_path, monkeypatch, {**files, "b/x.test.mjs": ""})
    assert targets(edges, "b/x.test.mjs") == ["tests/lane-node.sh"]
