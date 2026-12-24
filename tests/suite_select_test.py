"""`tests/suite-edges.py --select` as `tests/all.sh --changed` runs it, over a
real repository (#3244): which files count as unchanged, and what holds the
slowest suites back. What is an edge, and the rest of what a path selects, is in
suite_edges_test.py."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import fixture_identity
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests" / "suite-edges.py"


class Repo:
    def __init__(self, tmp_path, files):
        self.path = tmp_path / "repo"
        self.path.mkdir()
        self.git("init", "-q")
        fixture_identity.configure(self.path, tmp_path)
        self.suites = {f for f in files if f.endswith(("_test.py", ".test.sh"))}
        self.suites |= {f for f in files if f.endswith("Cargo.toml")}
        self.base = self.commit(files)

    def git(self, *args):
        ran = subprocess.run(
            ["git", *args], cwd=self.path, capture_output=True, text=True, check=True
        )
        return ran.stdout.strip()

    def commit(self, files):
        for rel, text in files.items():
            path = self.path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")
        return self.git("rev-parse", "HEAD")

    def select(self, base=None):
        """`(verdict, words)` for everything committed since the fixture."""
        paths = self.git("diff", "--name-only", "--no-renames", self.base, "HEAD")
        ran = subprocess.run(
            [
                *(sys.executable, SCRIPT, "--select"),
                *("--suites", " ".join(self.suites)),
                *("--base", base or self.base),
            ],
            cwd=self.path,
            input=paths,
            capture_output=True,
            text=True,
        )
        if ran.returncode:
            return "no answer", ran.stderr
        verdict, words = ran.stdout.rstrip("\n").split("\t")
        return verdict, words.split()


NOTHING = ("wide", [])
A_SUITES = ("dirs", ["a"])


def changed(tmp_path, name, old, new):
    repo = Repo(tmp_path, {name: old, "a/a_test.py": "", "b/b_test.py": ""})
    repo.commit({name: new})
    return repo.select()


@pytest.mark.parametrize(
    "name, old, new",
    [
        ("a/x.py", "# old\nx = 1\n", "# new\n# more\nx = 1\n"),
        ("a/x.py", "def f():\n    # old\n    return 1\n", "def f():\n    return 1\n"),
        ("a/x.sh", "# old\necho 1\n", "# new\necho 1\n"),
        ("a/x.sh", "a=(\n  1\n)\n", "a=(\n  # why\n  1\n)\n"),
        ("a/x.sh", "cat <<E\nx\nE\necho\n", "cat <<E\nx\nE\n# why\necho\n"),
        ("a/tool", "#!/usr/bin/env bash\n# old\n", "#!/usr/bin/env bash\n# new\n"),
        ("a/tool", "#!/usr/bin/python3\nx = 1\n", "#!/usr/bin/python3\n# n\nx = 1\n"),
        ("a/x.js", "// old\nf();\n", "// new\nf();\n"),
        ("a/x.ts", "/** old\n * a\n */\nf();\n", "/** new\n * b\n */\nf();\n"),
        ("a/x.ts", "f(`a`);\n// old\ng(`b`);\n", "f(`a`);\n// new\ng(`b`);\n"),
        ("a/x.rs", 'f("a");\n// old\ng("b");\n', 'f("a");\n// new\ng("b");\n'),
        ("a/x.rs", 'f(&\'a x, "b");\n// old\n""\n', 'f(&\'a x, "b");\n""\n'),
        ("a/x.toml", "# old\na = 1\n", "# new\na = 1\n"),
        ("tests/all.sh", "# old\necho\n", "# new\necho\n"),
        ("pyproject.toml", "# old\na = 1\n", "# new\na = 1\n"),
    ],
)
def test_a_change_to_comment_lines_alone_selects_nothing(tmp_path, name, old, new):
    assert changed(tmp_path, name, old, new) == NOTHING


@pytest.mark.parametrize(
    "name, old, new",
    [
        ("a/x.py", "x = 1  # old\n", "x = 1  # new\n"),
        ("a/x.py", "x = 1\n", "x = 1  # new\n"),
        ("a/x.py", "# old\nx = 1\n", "# new\nx = 2\n"),
        ("a/x.py", "x = 1\n", "# x = 1\n"),
        ("a/x.py", 'x = """\n# old\n"""\n', 'x = """\n# new\n"""\n'),
        ("a/x.py", '"""old"""\n', '"""new"""\n'),
        ("a/x.py", "# x\nx = 1\n", "# ruff: noqa\nx = 1\n"),
        ("a/x.py", "# /// script\n# a\n# ///\n", "# /// script\n# b\n# ///\n"),
        ("a/x.sh", "echo 1 # old\n", "echo 1 # new\n"),
        ("a/x.sh", "cat <<E\n# old\nE\n", "cat <<E\n# new\nE\n"),
        ("a/x.sh", "awk '\n# old\n1'\n", "awk '\n# new\n1'\n"),
        ("a/x.sh", "echo a \\\n  b\n", "echo a \\\n# new\n  b\n"),
        ("a/x.sh", "#!/bin/sh\necho\n", "#!/bin/bash\necho\n"),
        ("a/x.sh", "# a\necho\n", "# all.sh: serial (a)\necho\n"),
        ("a/x.sh", "if\n# old\n", "if\n# new\n"),
        ("a/x.js", "f(); // old\n", "f(); // new\n"),
        ("a/x.js", "f(`\n// old\n`);\n", "f(`\n// new\n`);\n"),
        ("a/x.js", "f(/`/, `\n// old\n`);\n", "f(/`/, `\n// new\n`);\n"),
        ("a/x.js", "f();\n", "/*\nf();\n*/\n"),
        ("a/x.js", "/* a */\n", "/* a */ f();\n"),
        ("a/x.rs", 'f("\n// old\n");\n', 'f("\n// new\n");\n'),
        ("a/x.rs", "/// old\nfn f() {}\n", "/// new\nfn f() {}\n"),
        ("a/x.toml", 'a = """\n# old\n"""\n', 'a = """\n# new\n"""\n'),
        ("a/x.py", "#!/usr/bin/python3\n", "# new\n#!/usr/bin/python3\n"),
        ("a/x.sh", "# all.sh: serial (a)\n", "# n\n" * 20 + "# all.sh: serial (a)\n"),
        ("a/x.sh", "# a\necho\n", "# shellcheck disable=SC1\necho\n"),
        ("a/x.py", "# a\nx = 1\n", "# type: ignore\nx = 1\n"),
        ("a/x.js", "/* a */\n", "/* eslint-disable */\n"),
        ("a/x.js", "f('\\\n// old\n');\n", "f('\\\n// new\n');\n"),
        ("a/x.js", "f(); /*\n// */ g();\n", "f(); /*\n// */ h();\n"),
        ("a/x.js", "f(`${g(`\n// old\n`)}`);\n", "f(`${g(`\n// new\n`)}`);\n"),
        ("a/x.tsx", "<p>\n// old\n</p>\n", "<p>\n// new\n</p>\n"),
        ("a/x.rs", 'f(r"\\", "\n// old\n");\n', 'f(r"\\", "\n// new\n");\n'),
        ("a/x.rs", "f(&'a \"don't\n// old\n\");\n", "f(&'a \"don't\n// new\n\");\n"),
        ("a/x.toml", 'a = """x" y\n# old\n"""\n', 'a = """x" y\n# new\n"""\n'),
        ("a/x.yaml", "a: |\n  # old\n", "a: |\n  # new\n"),
        ("a/x.md", "# old\n", "# new\n"),
    ],
)
def test_a_line_not_proven_a_comment_is_code(tmp_path, name, old, new):
    assert changed(tmp_path, name, old, new) == A_SUITES


def test_a_mode_change_beside_a_comment_is_a_change(tmp_path):
    repo = Repo(tmp_path, {"a/x.sh": "# old\n", "a/a_test.py": ""})
    (repo.path / "a/x.sh").chmod(0o755)
    repo.commit({"a/x.sh": "# new\n"})
    assert repo.select() == A_SUITES


def test_a_file_that_is_not_text_is_a_change(tmp_path):
    repo = Repo(tmp_path, {"a/x.py": "# old\n", "a/a_test.py": ""})
    (repo.path / "a/x.py").write_bytes(b"# \xff\n")
    repo.commit({})
    assert repo.select() == A_SUITES


def test_a_link_pointed_elsewhere_is_a_change(tmp_path):
    """Its content is the path it names, here one that starts like a comment."""
    repo = Repo(tmp_path, {"a/a_test.py": "", "a/#old": "", "a/#new": ""})
    link = repo.path / "a/x.py"
    link.symlink_to("#old")
    repo.base = repo.commit({})
    link.unlink()
    link.symlink_to("#new")
    repo.commit({})
    assert repo.select() == A_SUITES


def test_a_new_file_of_comments_alone_is_a_change(tmp_path):
    repo = Repo(tmp_path, {"a/a_test.py": ""})
    repo.commit({"a/x.py": "# new\n"})
    assert repo.select() == A_SUITES


def test_a_comment_only_file_leaves_the_rest_of_the_diff_selected(tmp_path):
    files = {"a/x.py": "# old\n", "a/a_test.py": "", "b/y.py": "", "b/b_test.py": ""}
    repo = Repo(tmp_path, files)
    repo.commit({"a/x.py": "# new\n", "b/y.py": "y = 1\n"})
    assert repo.select() == ("dirs", ["b"])


def test_a_base_git_cannot_read_is_no_answer(tmp_path):
    repo = Repo(tmp_path, {"a/x.py": "# old\n", "a/a_test.py": ""})
    repo.commit({"a/x.py": "# new\n"})
    assert repo.select(base="no-such-ref")[0] == "no answer"


CARGO, DRAIN, INSTALL = SLOW = (
    "flow/lane/Cargo.toml",
    "drain/drain_spec_test.py",
    "flow/install.test.sh",
)
HEAVY = {
    CARGO: "",
    "flow/lane/src/main.rs": 'include_str!("../../../b/used.txt");\n',
    DRAIN: "import drain\n",
    "drain/drain.py": 'run(os.path.join(HERE, "..", "b", "used.txt"))\n',
    "drain/other_test.py": "",
    INSTALL: 'bash "$here/../tests/all.sh"; cat "$here/../b/used.txt"\n',
    "flow/other.test.sh": "",
    "flow/mods.txt": "",
    "tests/all.sh": 'cat "$here/../b/listed.txt"\n',
    "tests/t_test.py": "",
    "tests/lane-cargo.sh": "",
    "b/b_test.py": "",
    "b/used.txt": "",
    "b/listed.txt": "",
}


@pytest.mark.parametrize(
    "path, words",
    [
        ("b/used.txt", ["b", DRAIN, INSTALL, CARGO]),
        ("tests/lane-cargo.sh", [CARGO, "tests"]),
        ("b/listed.txt", ["b"]),
        ("flow/mods.txt", [f"-{CARGO}", "flow"]),
        ("flow/lane/src/main.rs", ["flow"]),
        ("drain/drain.py", ["drain"]),
    ],
    ids=["edges", "own-lane", "only-through-tests", "beside", "own-crate", "own-dir"],
)
def test_a_slow_suite_runs_for_its_own_folder_and_edges_alone(tmp_path, path, words):
    repo = Repo(tmp_path, HEAVY)
    repo.commit({path: "changed\n"})
    assert repo.select() == ("dirs", words)


def slow_suites():
    spec = importlib.util.spec_from_file_location("suite_edges", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SLOW


def test_the_slow_suites_named_are_suites_of_this_repo():
    """A renamed one would run on every change to its directory again."""
    named = slow_suites()
    listed = subprocess.run(
        ["git", "ls-files", "--", *named], cwd=ROOT, capture_output=True, text=True
    )
    assert set(listed.stdout.split()) == set(named) >= set(SLOW)


SCRIPTS = {
    "flow/bin/tool": '#!/usr/bin/env bash\ncat "$root/b/data.txt"\n',
    "flow/tool.test.sh": 'bash "$here/bin/tool"\n',
    "flow/other.test.sh": "",
    "b/b_test.py": "",
    "b/data.txt": "",
    "c/c_test.py": 'run(ROOT / "flow" / "bin" / "tool")\n',
    "d/d_test.py": "",
}


def test_a_script_with_no_extension_is_placed_by_its_edges(tmp_path):
    repo = Repo(tmp_path, SCRIPTS)
    repo.commit({"flow/bin/tool": "#!/usr/bin/env bash\necho\n"})
    assert repo.select() == ("dirs", ["c/c_test.py", "flow"])


def test_a_deleted_script_with_no_extension_is_placed_by_what_names_it(tmp_path):
    chained = {
        "flow/run.sh": 'bash "$here/bin/tool"\n',
        "d/d_test.py": 'run(ROOT / "flow" / "run.sh")\n',
    }
    repo = Repo(tmp_path, {**SCRIPTS, **chained})
    (repo.path / "flow/bin/tool").unlink()
    repo.commit({})
    assert repo.select() == ("dirs", ["c/c_test.py", "d/d_test.py", "flow"])


def test_a_deleted_file_of_an_unknown_type_is_placed_by_what_names_it(tmp_path):
    files = {**SCRIPTS, "b/x.timer": "", "d/d_test.py": 'P = ROOT / "b" / "x.timer"\n'}
    repo = Repo(tmp_path, files)
    (repo.path / "b/x.timer").unlink()
    repo.commit({})
    assert repo.select() == ("dirs", ["b", "d/d_test.py"])


def test_a_script_with_no_extension_carries_a_change_to_what_runs_it(tmp_path):
    repo = Repo(tmp_path, SCRIPTS)
    repo.commit({"b/data.txt": "changed\n"})
    assert repo.select() == ("dirs", ["b", "c/c_test.py", "flow/tool.test.sh"])


@pytest.mark.parametrize("head", ["", "#!/usr/bin/env perl\n"])
def test_a_file_with_no_extension_and_no_known_language_runs_everything(tmp_path, head):
    repo = Repo(tmp_path, SCRIPTS)
    repo.commit({"flow/bin/odd": f"{head}x\n"})
    assert repo.select() == ("full", [])
