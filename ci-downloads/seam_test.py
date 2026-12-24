"""Tests for ci-downloads reading the gate a repo declares in its
`## End-to-end seam` section (#3225). The helpers are audit_test's."""

import json

import pytest
from audit_test import _gate, _repo, _run, _steps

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


def test_a_package_named_by_a_variable_is_listed_by_eye_not_dropped(tmp_path):
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": "spawnSync('npx', [pkg])\n"})
    (row,) = _rows(_run("--run", repo))
    assert (row["bucket"], row["file"], row["line"]) == (
        "check-by-eye",
        "run-tests.mjs",
        1,
    )


def test_a_spread_of_a_shared_argument_list_is_read(tmp_path):
    text = (
        "const BASE = ['run', '--with', 'cairosvg', 'python'];\n"
        "execFileSync('uv', [...BASE, 'x.py', out]);\n"
    )
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": text})
    (row,) = _rows(_run("--run", repo))
    assert (row["bucket"], row["line"], row["category"]) == (
        "unguarded",
        2,
        "uv-run-with",
    )


def test_a_quote_in_a_comment_inside_an_argument_list_drops_nothing(tmp_path):
    text = "execFileSync('uv', [\n  // don't\n  'run', '--with', 'x', 'p.py']);\n"
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": text})
    (row,) = _rows(_run("--run", repo))
    assert row["category"] == "uv-run-with"


def test_a_slash_marker_is_no_marker_in_shell_or_yaml(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", "uvx ruff // ci-download-ok: no\n")
    result = _run(path)
    assert result.returncode == 1 and "`uvx ruff`" in result.stdout, result.stderr


def test_spec_files_are_read_by_name(tmp_path):
    repo = _seam_repo(
        tmp_path, **{"run-tests.mjs": "", "a.spec.mjs": UV.format(flags="")}
    )
    (row,) = _rows(_run("--run", repo))
    assert row["file"] == "a.spec.mjs"


@pytest.mark.parametrize(
    "seam, files",
    [
        ("./e2e.sh", {"e2e.sh": "uvx ruff\n"}),
        ("bash scripts/check.sh --fast", {"scripts__check.sh": "uvx ruff\n"}),
        ("node run-tests.mjs -p 4", {"run-tests.mjs": "spawn('uvx', ['ruff'])\n"}),
        (
            "node --enable-source-maps -r ./pre.cjs run-tests.mjs",
            {"run-tests.mjs": "spawn('uvx', ['ruff'])\n", "pre.cjs": ""},
        ),
        ("uv run check.py", {"check.py": "run(['uvx', 'ruff'])\n"}),
        ("bun run-tests.ts", {"run-tests.ts": "spawn('uvx', ['ruff'])\n"}),
        (
            "yarn lint",
            {
                "package.json": '{"scripts": {"lint": "node l.mjs"}}',
                "l.mjs": "spawn('uvx', ['r'])\n",
            },
        ),
        (
            "node run-tests.mjs",
            {"run-tests.mjs": "x\n", "z.sandbox.mjs": UV.format(flags="")},
        ),
    ],
)
def test_a_seam_command_is_followed_to_the_file_it_runs(tmp_path, seam, files):
    repo = _seam_repo(tmp_path, seam=seam, **files)
    rows = _rows(_run("--run", repo))
    assert [r["bucket"] for r in rows] == ["unguarded"], rows


def test_inline_code_in_a_seam_command_names_no_file(tmp_path):
    repo = _seam_repo(tmp_path, seam="node -e 'process.exit(0)'")
    assert _rows(_run("--run", repo)) == []


def test_an_agents_md_that_cannot_be_read_is_not_checked_never_clean(tmp_path):
    (tmp_path / "AGENTS.md").write_bytes(b"\xff\xfe## End-to-end seam\n")
    (row,) = _rows(_run("--run", tmp_path))
    assert row["category"] == "seam-unread" and "AGENTS.md" in row["summary"]


def test_a_package_json_that_is_not_an_object_is_named_not_a_crash(tmp_path):
    repo = _seam_repo(tmp_path, seam="npm test", **{"package.json": "[]"})
    result = _run("--run", repo)
    (row,) = _rows(result)
    assert "package.json" in row["summary"] and "Traceback" not in result.stderr


def test_plain_mode_names_the_unread_seam_commands(tmp_path):
    repo = _seam_repo(tmp_path, seam="make check")
    result = _run(repo)
    assert result.returncode == 2 or "not checked" in result.stdout, result
    (repo / "justfile").write_text("a:\n    echo ok\n", encoding="utf-8")
    result = _run(repo)
    assert (result.returncode, "`make`" in result.stdout) == (0, True), result


def test_a_uv_run_with_hides_no_other_download_in_a_ci_step(tmp_path):
    path = _repo(
        tmp_path,
        _steps("- run: uv run --with playwright playwright install chromium"),
    )
    result = _run(path)
    assert (result.returncode, "`playwright install`" in result.stdout) == (1, True)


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
    path = _repo(tmp_path, _steps("- run: uv run --with pillow python x.py"))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, "")


def test_an_argument_list_that_starts_with_another_files_variable_is_listed(tmp_path):
    text = "import { BASE } from './b.mjs'\nexecFileSync('uv', [...BASE, 'x.py'])\n"
    repo = _seam_repo(tmp_path, **{"run-tests.mjs": text})
    (row,) = _rows(_run("--run", repo))
    assert (row["bucket"], row["file"], row["line"]) == (
        "check-by-eye",
        "run-tests.mjs",
        2,
    )
