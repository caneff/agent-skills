"""Tests for orphan-files' mechanical pass over the fixture repo and its answer key."""

import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import fixture_identity
from audit import (
    IndexFailed,
    _references,
    env_rows,
    orphan_rows,
    read_tracked,
    run_audit,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")


def _git_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "add", "-A", "-f"], check=True)
    return str(path)


@pytest.fixture
def fixture_repo(tmp_path):
    dest = tmp_path / "repo"
    shutil.copytree(os.path.join(FIX, "repo"), dest)
    return _git_repo(dest)


def _key(rows):
    return sorted((r["file"], r["category"], r["extra"]["subject"]) for r in rows)


def _answer_key():
    with open(os.path.join(FIX, "answer-key.json"), encoding="utf-8") as f:
        return json.load(f)


def test_fixture_repo_matches_the_answer_key(fixture_repo):
    rows = run_audit(fixture_repo)
    assert _key(rows) == sorted(tuple(x) for x in _answer_key()["mechanical"])
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)


def test_a_referenced_script_is_not_reported_and_names_who_reached_it():
    files = {
        "scripts/used.py": "print(1)\n",
        ".github/workflows/ci.yml": "- run: python scripts/used.py\n",
    }
    assert orphan_rows(files) == []
    assert _references("scripts/used.py", files) == [
        {"file": ".github/workflows/ci.yml", "kind": "workflow"}
    ]


def test_an_unreferenced_script_is_reported_with_its_class():
    (row,) = orphan_rows({"scripts/stale.py": "print(1)\n", "README.md": "hi\n"})
    assert row["category"] == "unreferenced-file"
    assert row["extra"]["file_class"] == "script"


@pytest.mark.parametrize(
    "files",
    [
        {"pkg/helper.py": "", "pkg/main.py": "from pkg.helper import x\n"},
        {"pkg/helper.py": "", "pkg/main.py": "from . import helper\n"},
        {"pkg/helper.py": "", "pkg/main.py": "import helper\n"},
        {"lib/helper.js": "", "lib/main.js": "const h = require('./helper');\n"},
        {"lib/helper.js": "", "lib/main.js": "import h from './helper.js';\n"},
        {"run.sh": "", "Makefile": "all:\n\tbash ./run.sh\n"},
    ],
)
def test_an_import_or_path_string_counts_as_a_reference(files):
    reported = [r["file"] for r in orphan_rows(files)]
    assert not [f for f in reported if "helper" in f or f == "run.sh"], reported


def test_a_name_inside_a_longer_name_is_not_a_reference():
    rows = orphan_rows(
        {"scripts/used.py": "", "README.md": "see reused.py and used.pyc\n"}
    )
    assert [r["file"] for r in rows] == ["scripts/used.py"]


def test_a_file_is_not_a_reference_to_itself():
    rows = orphan_rows({"scripts/a.py": "# scripts/a.py\n"})
    assert [r["file"] for r in rows] == ["scripts/a.py"]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "skills/x/SKILL.md",
        "AGENTS.md",
        "tests/test_a.py",
        "a_test.py",
        "pkg/__init__.py",
        "conftest.py",
        ".github/workflows/ci.yml",
        "package.json",
        "src/app.ts.map",
    ],
)
def test_entry_by_convention_is_never_a_candidate(path):
    assert orphan_rows({path: "x\n"}) == []


def test_env_var_read_and_set_nowhere_is_reported_with_its_default_flag():
    files = {"a.py": "import os\nos.environ['X_URL']\nos.environ.get('Y_URL', 'd')\n"}
    rows = env_rows(files)
    assert sorted((r["extra"]["subject"], r["extra"]["has_default"]) for r in rows) == [
        ("X_URL", False),
        ("Y_URL", True),
    ]
    assert {r["category"] for r in rows} == {"env-read-never-set"}


@pytest.mark.parametrize(
    "setter_file, text",
    [
        ("run.sh", "export X_URL=1\n"),
        ("ci.yml", "env:\n  X_URL: 1\n"),
        (".env", "X_URL=1\n"),
        ("t.py", "monkeypatch.setenv('X_URL', '1')\n"),
        ("t.py", "os.environ['X_URL'] = '1'\n"),
        ("t.js", "process.env.X_URL = '1';\n"),
        ("conf.json", '{"env": {"X_URL": "1"}}\n'),
    ],
)
def test_an_env_var_set_anywhere_is_not_reported(setter_file, text):
    files = {"a.py": "import os\nos.environ['X_URL']\n", setter_file: text}
    assert [r for r in env_rows(files) if r["extra"]["subject"] == "X_URL"] == [], files


def test_a_platform_variable_is_not_reported():
    files = {"a.py": "os.environ['HOME']\nos.environ['GITHUB_TOKEN']\n"}
    assert env_rows(files) == []


def test_js_reads_are_found():
    rows = env_rows({"a.js": "const u = process.env.API_URL; process.env['B_URL'];\n"})
    assert sorted(r["extra"]["subject"] for r in rows) == ["API_URL", "B_URL"]


def test_a_config_key_read_in_shell_is_read():
    files = {".env": "FLAG=1\n", "run.sh": 'echo "$FLAG"\n'}
    assert env_rows(files) == []


def test_a_config_key_named_only_where_it_is_set_is_reported():
    (row,) = env_rows({".env": "FLAG_X=1\n", "ci.yml": "env:\n  FLAG_X: 1\n"})
    assert row["category"] == "config-set-never-read"
    assert row["extra"]["subject"] == "FLAG_X"


def test_a_lockfile_is_not_a_config_source():
    assert env_rows({"package-lock.json": '{"ABC_DEF": 1}\n'}) == []


@pytest.mark.parametrize(
    "path, text",
    [
        ("conf/app.yaml", "retry_limit: 3\nlegacy-timeout: 1\n"),
        ("conf/app.json", '{"retry_limit": 3, "legacy-timeout": 1}\n'),
        ("conf/app.toml", "retry_limit = 3\nlegacy-timeout = 1\n"),
    ],
)
def test_an_ordinary_config_key_nothing_mentions_is_reported(path, text):
    rows = env_rows({path: text})
    assert sorted(r["extra"]["subject"] for r in rows) == [
        "legacy-timeout",
        "retry_limit",
    ]
    assert {r["category"] for r in rows} == {"config-set-never-read"}


def test_an_ordinary_config_key_read_elsewhere_is_not_reported():
    files = {"conf/app.yaml": "retry_limit: 3\n", "a.py": "cfg['retry_limit']\n"}
    assert env_rows(files) == []


@pytest.mark.parametrize(
    "path",
    [
        "package.json",
        "pyproject.toml",
        "uv.lock",
        "yarn.lock",
        ".github/ci.yml",
        "tests/conf.yaml",
        "x/fixtures/conf.json",
        "tsconfig.json",
    ],
)
def test_ordinary_keys_in_lockfiles_manifests_and_test_files_are_not_checked(path):
    text = {".json": '{"retry_limit": 1}\n', ".toml": "retry_limit = 1\n"}.get(
        os.path.splitext(path)[1], "retry_limit: 1\n"
    )
    assert env_rows({path: text}) == []
    assert len(env_rows({"conf/ok" + os.path.splitext(path)[1]: text})) <= 1


def test_a_submodule_and_a_directory_symlink_are_skipped_not_a_failure(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    subprocess.run(["git", "-C", str(sub), "init", "-q"], check=True)
    (sub / "f.txt").write_text("x\n")
    subprocess.run(["git", "-C", str(sub), "add", "f.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(sub), *fixture_identity.c_args(), "commit", "-qm", "i"],
        check=True,
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x\n")
    (repo / "real").mkdir()
    (repo / "real" / "b.py").write_text("y\n")
    os.symlink("real", repo / "link")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "update-index",
            "--add",
            "--cacheinfo",
            f"160000,{subprocess.check_output(['git', '-C', str(sub), 'rev-parse', 'HEAD'], text=True).strip()},subm",
        ],
        check=True,
    )
    (repo / "subm").mkdir()
    subprocess.run(
        ["git", "-C", str(repo), "add", "-A", "-f", "a.py", "real", "link"], check=True
    )
    listed = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files", "-s"], text=True
    )
    assert "160000" in listed and "120000" in listed
    assert set(read_tracked(str(repo))) == {"a.py", "real/b.py"}


def test_an_untracked_or_missing_repo_fails_rather_than_returning_no_findings(tmp_path):
    with pytest.raises(IndexFailed, match="git ls-files"):
        run_audit(str(tmp_path))


def test_a_repo_with_no_tracked_files_fails(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    with pytest.raises(IndexFailed, match="no tracked files"):
        run_audit(str(tmp_path))


def test_a_tracked_file_that_cannot_be_read_fails(tmp_path):
    (tmp_path / "a.py").write_text("x\n")
    _git_repo(tmp_path)
    os.remove(tmp_path / "a.py")
    with pytest.raises(IndexFailed, match=r"a\.py"):
        read_tracked(str(tmp_path))


def test_a_binary_file_is_skipped_not_a_failure(tmp_path):
    (tmp_path / "a.py").write_text("x\n")
    (tmp_path / "b.bin").write_bytes(b"\xff\xfe\x00")
    _git_repo(tmp_path)
    assert set(read_tracked(str(tmp_path))) == {"a.py"}


def test_cli_prints_rows_and_exits_zero(fixture_repo):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), "--run", fixture_repo],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert len(r.stdout.splitlines()) == len(_answer_key()["mechanical"])


def test_cli_exits_non_zero_with_no_stdout_when_the_index_fails(tmp_path):
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), "--run", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and r.stdout == "", r.stdout + r.stderr
    assert "orphan-files" in r.stderr
