"""Tests for test-audit's prose-assertion detectors and `--prose-gate` (#1959)."""

import ast
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from audit import EXIT_UNABLE, PROSE_SMELL, main, scan_path
from audit_prose import is_prose_assertion, is_shell_prose_test
from audit_test_support import func_from, main_stderr


@pytest.mark.parametrize(
    "source, expected",
    [
        ("def test_x():\n    assert 'a sentence' in SKILL.read_text()\n", False),
        # a test that runs code is not a prose assertion, whatever it greps
        (
            "def test_x():\n    out = render('SKILL.md')\n    assert 'a sentence' in out\n",
            False,
        ),
        (
            "def test_x():\n    text = open('SKILL.md').read()\n    assert parse(text) == 3\n",
            False,
        ),
        # a non-containment assertion is not a prose assertion, even over a prose read
        (
            "def test_x():\n    text = open('SKILL.md').read()\n    assert len(text) == 3\n",
            False,
        ),
        # a generic method name on code under test is a call into that code
        (
            "def test_x():\n    out = report.format('SKILL.md')\n    assert 'a sentence' in out\n",
            False,
        ),
        (
            "def test_x():\n    out = T.resolve('SKILL.md')\n    assert 'a sentence' in out\n",
            False,
        ),
        (
            "def test_x():\n    text = (ROOT / 'SKILL.md').read_text()\n    assert 'a sentence' in text\n",
            True,
        ),
    ],
)
def test_is_prose_assertion(source, expected):
    assert is_prose_assertion(func_from(source)) is expected


def test_is_prose_assertion_follows_a_module_constant_prose_path():
    assert is_prose_assertion(
        func_from("def test_x():\n    assert 'a sentence' in SKILL.read_text()\n"),
        {"SKILL"},
    )


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            'set -euo pipefail\nskill="$here/SKILL.md"\ngrep -q \'a sentence\' "$skill" || exit 1\n',
            True,
        ),
        (
            'check() {\n  case "$1" in\n    *"x"*) ;;\n    *) exit 1 ;;\n  esac\n}\n'
            "check \"$(sed -n '/^## A$/,/^## B$/p' SKILL.md)\"\n",
            True,
        ),
        ("grep -q x SKILL.md\nbash ./run-the-thing.sh\n", False),
        ('out=$(python3 gen.py)\ngrep -q x "$out"\n', False),
        ("grep -q x not-prose.txt\n", False),
        # shell: a command run through a quoted path, a substitution or `command`
        ('grep -q x SKILL.md\n"$here/render.sh"\n', False),
        ('grep -q x SKILL.md\nout=$("$here/run.sh")\n', False),
        ('grep -q x SKILL.md\nout="${v:-$(render)}"\n', False),
        ('grep -q x SKILL.md\necho "`./run.sh`"\n', False),
        ("grep -q x SKILL.md\ncommand ./run.sh\n", False),
        # the repo root a prose test finds by `git rev-parse` is a path, not code run
        (
            'root=$(git rev-parse --show-toplevel)\ngrep -q x "$root/SKILL.md"\n',
            True,
        ),
        ("grep -q x SKILL.md\ngit commit -qm x\n", False),
    ],
)
def test_is_shell_prose_test(source, expected):
    assert is_shell_prose_test(source) is expected


def test_scan_path_flags_prose_tests_by_language():
    """the detector is wired into scanning: a prose Python test, a prose
    shell test, and a test that runs code"""
    tmp = tempfile.mkdtemp()
    try:
        with Path(tmp, "test_prose.py").open("w", encoding="utf-8") as f:
            f.write(
                "from pathlib import Path\nSKILL = Path('SKILL.md')\n\n"
                "def test_prose():\n    assert 'a sentence' in SKILL.read_text()\n\n"
                "def test_code():\n    assert render(SKILL) == 3\n"
            )
        with Path(tmp, "prose.test.sh").open("w", encoding="utf-8") as f:
            f.write("grep -q 'a sentence' SKILL.md\n")
        with Path(tmp, "code.test.sh").open("w", encoding="utf-8") as f:
            f.write("grep -q 'a sentence' SKILL.md\nbash ./run.sh\n")
        found = sorted(
            (Path(p).name, line)
            for p, line, smell in scan_path(tmp)
            if smell == PROSE_SMELL
        )
        assert found == [("prose.test.sh", 1), ("test_prose.py", 4)], found
    finally:
        shutil.rmtree(tmp)


# ---- --prose-gate (#1959) ----

PROSE_TEST = (
    "from pathlib import Path\nSKILL = Path('SKILL.md')\n\n"
    "def section(name):\n    return SKILL.read_text().split(name)[1]\n\n"
    "def test_says_it():\n    assert 'a sentence' in section('Head')\n"
)


def _tree(tmp_path, files):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return str(tmp_path)


@pytest.fixture(autouse=True)
def _no_baseline(monkeypatch):
    import audit

    monkeypatch.setattr(audit, "PROSE_BASELINE", set())


def test_prose_gate_fails_naming_the_file_and_the_test(tmp_path, capsys):
    code = main(
        ["audit.py", "--prose-gate", _tree(tmp_path, {"d/x_test.py": PROSE_TEST})]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "d/x_test.py:7: test_says_it: prose-assertion" in captured.out
    assert "Write a test that runs the code the rule" in captured.err


def test_prose_gate_passes_a_test_that_runs_code_and_a_needle_that_reads_nothing(
    tmp_path,
):
    root = _tree(
        tmp_path,
        {
            "d/x_test.py": (
                "import mod\n\ndef test_runs():\n    assert 'a sentence' in mod.render('SKILL.md')\n\n"
                "def test_constant():\n    assert 'GLOSSARY.md' in mod.GATED['x']\n"
            ),
        },
    )
    code, err = main_stderr(["audit.py", "--prose-gate", root])
    assert code == 0, err
    assert "read 1 test files" in err


def test_prose_gate_skips_fixtures_and_baselined_tests(tmp_path, monkeypatch):
    import audit

    monkeypatch.setattr(
        audit,
        "PROSE_BASELINE",
        {
            (
                "create-lmd-page/skill_test.py",
                "test_edit_section_states_that_a_failure_stops_it",
            )
        },
    )
    root = _tree(
        tmp_path,
        {
            "fixtures/x_test.py": PROSE_TEST,
            "fixtures/unparsable_test.py": "def (:\n",
            "d/ok_test.py": "def test_a():\n    assert 1 + 1 == 2\n",
            "create-lmd-page/skill_test.py": PROSE_TEST.replace(
                "test_says_it", "test_edit_section_states_that_a_failure_stops_it"
            ),
        },
    )
    assert main_stderr(["audit.py", "--prose-gate", root])[0] == 0


def test_prose_gate_that_reads_no_test_file_is_unable_not_clean(tmp_path):
    code, err = main_stderr(
        ["audit.py", "--prose-gate", _tree(tmp_path, {"README.md": "x"})]
    )
    assert code == EXIT_UNABLE
    assert "read no test file" in err


def test_prose_gate_that_cannot_parse_a_file_is_unable_not_clean(tmp_path):
    code, err = main_stderr(
        ["audit.py", "--prose-gate", _tree(tmp_path, {"d/x_test.py": "def (:\n"})]
    )
    assert code == EXIT_UNABLE
    assert "crashed" in err


def test_prose_gate_reaches_shell_tests(tmp_path):
    root = _tree(tmp_path, {"d/p.test.sh": "grep -q 'a sentence' SKILL.md\n"})
    assert main_stderr(["audit.py", "--prose-gate", root])[0] == 1


def test_a_test_that_goes_through_a_prose_helper_is_flagged_and_a_code_helper_is_not():
    import audit_prose
    import audit_smells

    tree = ast.parse(
        PROSE_TEST
        + "\ndef run(x):\n    return subprocess.run(x)\n\ndef test_code():\n    assert 'a' in run(SKILL.read_text())\n"
    )
    names = audit_prose.prose_names(tree)
    helpers = audit_prose.prose_helpers(tree, names)
    flagged = [
        f.name
        for f in audit_smells.walk_test_functions(tree)
        if is_prose_assertion(f, names, helpers)
    ]
    assert flagged == ["test_says_it"]


def test_a_baseline_entry_whose_test_is_not_flagged_is_stale_and_fails(
    tmp_path, monkeypatch, capsys
):
    import audit

    monkeypatch.setattr(audit, "PROSE_BASELINE", {("d/gone_test.py", "test_gone")})
    root = _tree(tmp_path, {"d/ok_test.py": "def test_a():\n    assert 1 + 1 == 2\n"})
    assert main(["audit.py", "--prose-gate", root]) == 1
    assert "stale PROSE_BASELINE entry" in capsys.readouterr().out


def test_prose_gate_that_cannot_read_one_file_is_unable_not_clean(
    tmp_path, monkeypatch, capsys
):
    root = _tree(
        tmp_path,
        {
            "d/ok_test.py": "def test_a():\n    assert 1 + 1 == 2\n",
            "d/bad_test.py": "def test_b():\n    assert 2 == 2\n",
        },
    )
    (tmp_path / "d" / "bad_test.py").chmod(0)
    try:
        if os.access(tmp_path / "d" / "bad_test.py", os.R_OK):
            pytest.skip("running as a user that reads mode-000 files")
        assert main(["audit.py", "--prose-gate", root]) == EXIT_UNABLE
    finally:
        (tmp_path / "d" / "bad_test.py").chmod(0o644)


def test_the_seam_wiring_fails_on_a_prose_test(tmp_path):
    """The suite `test-audit/prose-gate.test.sh` itself exits non-zero on a tree holding a prose-only test
    (a wrapper that swallowed the gate's status would pass the real tree and every fixture test above)."""
    import subprocess

    here = Path(__file__).resolve().parent
    repo = here.parent
    for rel in (
        "test-audit/audit.py",
        "test-audit/audit_prose.py",
        "test-audit/audit_smells.py",
        "test-audit/prose-gate.test.sh",
        "all-audits/harness/auditlib.py",
        "common/shellcmd.py",
    ):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(repo, rel), dest)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "x_test.py").write_text(PROSE_TEST)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, env=env)
    run = subprocess.run(
        ["bash", "test-audit/prose-gate.test.sh"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=env,
    )
    assert run.returncode == 1, run.stderr
    assert "d/x_test.py:7: test_says_it" in run.stdout
