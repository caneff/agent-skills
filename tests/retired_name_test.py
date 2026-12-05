"""No tracked file says the retired skill's name.

# all.sh: repo-wide (scans every tracked file)

The name is built from two halves so this file does not carry it. The scan
reads file contents and paths, case-insensitively, over `git ls-files`.
Exempt: the dated records (`docs/research`, `docs/adr`, the friction log).
"""

import subprocess
from pathlib import Path

import pytest
from tracked_scan import GIT_ENV, hits

ROOT = str(Path(__file__).resolve().parent.parent)
WORD = b"burn" + b"down"
EXEMPT_DIRS = ("docs/research/", "docs/adr/")
EXEMPT_FILES = ("docs/agents/friction-log.md",)


def offenders(root):
    """Tracked paths under `root` that carry the word in name or content and are not exempt."""
    return list(
        dict.fromkeys(
            path
            for path, _, _ in hits(root, WORD)
            if path not in EXEMPT_FILES and not path.startswith(EXEMPT_DIRS)
        )
    )


def test_no_live_file_names_the_retired_skill():
    bad = offenders(ROOT)
    assert bad == [], f"the retired skill's name is back in tracked files: {bad}"


@pytest.fixture
def repo(tmp_path):
    def make(files):
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
        for rel, text in files.items():
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=GIT_ENV, check=True)
        return str(tmp_path)

    return make


def test_the_word_in_a_live_file_is_found_in_any_case(repo):
    root = repo(
        {"a/SKILL.md": "see " + WORD.decode().title() + "\n", "b.md": "clean\n"}
    )
    assert offenders(root) == ["a/SKILL.md"]


def test_the_word_in_a_tracked_path_is_found(repo):
    root = repo({"x/" + WORD.decode() + ".md": "clean\n"})
    assert offenders(root) == ["x/" + WORD.decode() + ".md"]


def test_exempt_paths_pass(repo):
    w = WORD.decode()
    files = dict.fromkeys(
        ("docs/research/r.md", "docs/adr/0001.md", "docs/agents/friction-log.md"),
        w + "\n",
    )
    assert offenders(repo(files)) == []


def test_the_landing_script_is_no_longer_exempt(repo):
    root = repo({"implement-spec/retire_landing.py": WORD.decode() + "\n"})
    assert offenders(root) == ["implement-spec/retire_landing.py"]


def test_a_live_file_under_docs_is_not_exempt(repo):
    root = repo({"docs/agents/other.md": WORD.decode() + "\n"})
    assert offenders(root) == ["docs/agents/other.md"]
