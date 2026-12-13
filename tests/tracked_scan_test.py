"""What the tracked-file scanners take for test code: `tracked_scan.is_test_code`."""

import subprocess

import pytest
from tracked_scan import GIT_ENV, is_test_code, production_python


def repo(tmp_path, files):
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=tmp_path, env=GIT_ENV, check=True)
    return tmp_path


@pytest.mark.parametrize(
    "rel",
    [
        "a/thing_test.py",
        "a/conftest.py",
        "tests/helper.py",
        "a/fixtures/sample.py",
    ],
)
def test_a_path_alone_makes_these_test_code(tmp_path, rel):
    assert is_test_code(repo(tmp_path, {rel: "x = 1\n"}), rel)


def test_a_helper_module_opts_in_with_a_marker_line(tmp_path):
    root = repo(tmp_path, {"a/stubs.py": '"""Stubs."""\n\n# test-only: a suite\'s\n'})
    assert is_test_code(root, "a/stubs.py")


@pytest.mark.parametrize(
    "text",
    [
        "x = 1\n",
        'MARKER = "# test-only:"\n',
        "    # test-only: indented\n",
        "# test-only:\n",
        "# test-only: \n",
        'STUB = """\n# test-only: inside a string\n"""\n',
        'S = """\n# test-only: x\n"""\nif S:\n    # test-only: indented\n    pass\n',
        "# test-only without a colon\n",
    ],
)
def test_no_whole_marker_line_leaves_a_module_production(tmp_path, text):
    assert not is_test_code(
        repo(tmp_path, {"a/run_fixtures.py": text}), "a/run_fixtures.py"
    )


def test_production_python_is_the_tracked_python_that_is_not_test_code(tmp_path):
    root = repo(
        tmp_path,
        {
            "a/real.py": "x = 1\n",
            "a/stubs.py": "# test-only: a suite's\n",
            "a/real_test.py": "x = 1\n",
            "a/notes.md": "x\n",
        },
    )
    assert production_python(root) == ["a/real.py"]
