"""Tests for ci-downloads reading the gate a repo declares in its
`## End-to-end seam` section (#3225). The helpers are audit_test's."""

import json

import pytest
from audit_test import _gate, _run

SEAM = "## End-to-end seam\n\n- **Seam**: `{seam}`\n- **Blind to**: nothing\n"
UV = "execFileSync('uv', ['run', {flags}'--with', 'pillow', 'python', 'x.py'])\n"


def _seam_repo(tmp_path, seam="node run-tests.mjs", **files):
    _gate(tmp_path, "AGENTS.md", SEAM.format(seam=seam))
    for rel, text in files.items():
        _gate(tmp_path, rel.replace("__", "/"), text)
    return tmp_path


def _rows(result):
    assert result.returncode == 0, (result.stdout, result.stderr)
    return [json.loads(line) for line in result.stdout.splitlines()]


def test_a_repo_with_a_declared_seam_and_no_other_gate_is_audited(tmp_path):
    repo = _seam_repo(
        tmp_path,
        **{
            "run-tests.mjs": "// runs the tests\n",
            "a.test.mjs": "\n" + UV.format(flags=""),
        },
    )
    (row,) = _rows(_run("--run", repo))
    assert (row["bucket"], row["file"], row["line"], row["category"]) == (
        "unguarded",
        "a.test.mjs",
        2,
        "uv-run-with",
    )


def test_uv_run_with_offline_passes_in_an_argument_list(tmp_path):
    repo = _seam_repo(
        tmp_path,
        **{"run-tests.mjs": "", "a.test.mjs": UV.format(flags="'--offline', ")},
    )
    assert _rows(_run("--run", repo)) == []


def test_the_seam_script_itself_is_read(tmp_path):
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": "spawnSync('uvx', ['ruff'])\n"})
    (row,) = _rows(_run("--run", repo))
    assert (row["file"], row["category"]) == ("run-tests.mjs", "uvx-fetch")


def test_npm_scripts_are_followed_to_the_files_they_run(tmp_path):
    repo = _seam_repo(
        tmp_path,
        seam="npm run -s lint && npm test",
        **{
            "package.json": json.dumps(
                {"scripts": {"lint": "node lint.mjs", "test": "node run-tests.mjs"}}
            ),
            "lint.mjs": "",
            "run-tests.mjs": "spawnSync('uvx', ['ruff'])\n",
        },
    )
    (row,) = _rows(_run("--run", repo))
    assert row["file"] == "run-tests.mjs"


def test_a_python_test_argument_list_is_read(tmp_path):
    repo = _seam_repo(
        tmp_path,
        seam="python3 check.py",
        **{
            "check.py": "",
            "x_test.py": 'subprocess.run(["uv", "run", "--with", "x", "p.py"])\n',
        },
    )
    (row,) = _rows(_run("--run", repo))
    assert (row["file"], row["line"], row["category"]) == (
        "x_test.py",
        1,
        "uv-run-with",
    )


def test_a_reasoned_marker_passes_an_argument_list(tmp_path):
    text = "// ci-download-ok: runs once, cached\n" + UV.format(flags="")
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": "", "a.test.mjs": text})
    assert _rows(_run("--run", repo)) == []


def test_a_package_named_by_a_variable_is_no_finding(tmp_path):
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": "spawnSync('npx', [pkg])\n"})
    assert _rows(_run("--run", repo)) == []


@pytest.mark.parametrize(
    "seam, files, named",
    [
        ("node gone.mjs", {}, "gone.mjs"),
        ("make check", {}, "make"),
        ("npm run -s nope", {"package.json": '{"scripts": {}}'}, "nope"),
        ("node run.rb", {"run.rb": ""}, "run.rb"),
    ],
)
def test_a_seam_script_that_cannot_be_read_is_named_not_applicable_never(
    tmp_path, seam, files, named
):
    repo = _seam_repo(tmp_path, seam=seam, **files)
    result = _run("--run", repo)
    (row,) = _rows(result)
    assert (row["bucket"], row["category"]) == ("check-by-eye", "seam-unread")
    assert row["summary"].startswith("not checked: ") and named in row["summary"]
    assert "not applicable" not in result.stdout


def test_a_repo_with_no_seam_and_no_gate_file_is_still_not_applicable(tmp_path):
    _gate(tmp_path, "AGENTS.md", "# A repo\n\nNo seam section here.\n")
    (tmp_path / "a.test.mjs").write_text(UV.format(flags=""), encoding="utf-8")
    result = _run("--run", tmp_path)
    assert (result.returncode, result.stdout) == (
        3,
        "not applicable: no .github/ or local gate file\n",
    )


def test_a_seam_section_naming_no_command_is_not_checked(tmp_path):
    _gate(tmp_path, "AGENTS.md", "## End-to-end seam\n\n- **Blind to**: all\n")
    (row,) = _rows(_run("--run", tmp_path))
    assert row["category"] == "seam-unread" and "no `Seam`" in row["summary"]


@pytest.mark.parametrize(
    "line, found",
    [
        ("uv run --with pillow python x.py", True),
        ("uv run --with=pillow python x.py", True),
        ("uv run --offline --with pillow python x.py", False),
        ("uv --offline run --with pillow python x.py", False),
        ("UV_OFFLINE=1 uv run --with pillow python x.py", False),
        ("uv run python x.py --with pillow", False),
        ("uv run python x.py", False),
    ],
)
def test_uv_run_with_in_a_shell_gate(tmp_path, line, found):
    path = _gate(tmp_path, "tests/all.sh", line + "\n")
    result = _run(path)
    assert result.returncode == (1 if found else 0), (result.stdout, result.stderr)
    assert ("uv run --with" in result.stdout) == found


def test_uv_run_with_is_no_finding_in_a_ci_step(tmp_path):
    from audit_test import _repo, _steps

    path = _repo(tmp_path, _steps("- run: uv run --with pillow python x.py"))
    assert (_run(path).returncode, _run(path).stdout) == (0, "")
