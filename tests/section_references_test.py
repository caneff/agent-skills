"""`tests/check-section-references.py` over the tree and over one small git repo per case.

# all.sh: prose-check (reads the tree's Markdown: a Markdown-only change in a directory with no suites runs it)

Each case below is the tracked files of a throwaway repo (`tmp_path`), checked with
`SECTION_REFERENCES_ROOT` pointing at it. A valid case is accepted; an invalid one is rejected
for its own reason: the checker's message for it is asserted, so a case that fails on a crash
or a setup error does not count as "rejected".
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from section_reference_invalid_cases import INVALID, INVALID_MESSAGES
from section_reference_valid_cases import VALID

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tests" / "check-section-references.py"


def run_checker(files, tmp_path):
    """(exit status, output) of the checker over a repo holding `files` ({path: text})."""
    repo = tmp_path / "repo"
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    done = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=ROOT,
        env={**os.environ, "SECTION_REFERENCES_ROOT": str(repo)},
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout + done.stderr


def test_the_real_tree_has_no_dangling_section_reference():
    done = subprocess.run(
        [sys.executable, str(CHECKER)], cwd=ROOT, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("name", sorted(VALID))
def test_a_valid_case_is_accepted(name, tmp_path):
    status, output = run_checker(VALID[name], tmp_path)
    assert status == 0, output


@pytest.mark.parametrize("name", sorted(INVALID))
def test_an_invalid_case_is_rejected_for_its_own_reason(name, tmp_path):
    status, output = run_checker(INVALID[name], tmp_path)
    assert status != 0, f"checker accepted {name}"
    assert INVALID_MESSAGES[name] in output, output
