"""Tests for ci-downloads' checker, over copies of five real CI files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"


def _run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, str(HERE / "audit.py"), *map(str, args)],
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=60,
    )


def _repo(tmp_path, workflow, package=None, lock=None):
    """A repo holding one workflow file, and optionally a package.json and lock."""
    path = tmp_path / ".github" / "workflows" / "ci.yml"
    path.parent.mkdir(parents=True)
    path.write_text(workflow, encoding="utf-8")
    if package is not None:
        (tmp_path / "package.json").write_text(json.dumps(package), encoding="utf-8")
    if lock is not None:
        (tmp_path / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
    return path


def _steps(*steps):
    """A one-job workflow whose steps are `steps`, each YAML list item text."""
    body = "".join(f"      {s}\n" for step in steps for s in step.split("\n"))
    return f"on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n{body}"


def _findings(result):
    return result.stdout.splitlines()


def test_career_ops_unguarded_playwright_install_is_the_one_finding():
    path = FIX / "career-ops" / ".github" / "workflows" / "test.yml"
    result = _run(path)
    assert result.returncode == 1, result.stderr
    assert "`playwright install`" in result.stdout, result.stdout
    assert len(_findings(result)) == 1, result.stdout
    assert _findings(result)[0].startswith(f"{path}:46: `playwright install`")


@pytest.mark.parametrize(
    "rel",
    [
        "sudoku-kit/.github/workflows/ci.yml",
        "sudokumaker-custom-constraints/.github/workflows/ci.yml",
        "penpa-edit/.github/actions/setup-tests/action.yml",
        "sudokupad-scripts/.github/actions/setup-repo/action.yml",
    ],
)
def test_a_guarded_real_file_is_clean(rel):
    result = _run(FIX / rel)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_repo_directory_scans_its_github_folder():
    result = _run(FIX / "career-ops")
    assert result.returncode == 1, result.stderr
    assert "test.yml:46:" in result.stdout


@pytest.mark.parametrize(
    "command",
    [
        "playwright install chromium",
        "uv run playwright install chromium",
        "python3 -m playwright install",
        "npx playwright install-deps chromium",
        "curl -fsSL https://x.test/i.sh | sh",
        "curl -fsSL https://x.test/i.sh | sudo bash -s -- -y",
        "wget https://x.test/tool.tar.gz",
        "sudo wget -q https://x.test/tool.tar.gz",
        "pip install ruff",
        "python -m pip install -r requirements.txt",
        "uv pip install ruff",
        "go install golang.org/x/tools/gopls@latest",
        "cargo install ripgrep",
        "npx cowsay hi",
        "npx --yes cowsay@1.2.3 hi",
        "npm ci && pip3 install ruff",
        "if true; then pip install ruff; fi",
        "FOO=1 pip install ruff",
        'echo "$(wget -qO- https://x.test)"',
    ],
)
def test_a_per_run_download_is_a_finding(tmp_path, command):
    path = _repo(tmp_path, _steps(f"- run: |\n    {command}"))
    result = _run(path)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "every run" in result.stdout, result.stdout
    assert len(_findings(result)) == 1, result.stdout
    assert _findings(result)[0].startswith(f"{path}:7: "), result.stdout


@pytest.mark.parametrize(
    "command",
    [
        "npm ci",
        "npm install --ignore-scripts",
        "uv sync",
        "sudo apt-get update && sudo apt-get install -y wget curl",
        "npx tsc --noEmit",
        "npx --no-install cowsay",
        "curl -fsSL https://x.test/data.json -o data.json",
        "curl -s https://x.test | jq .name",
        "# pip install ruff",
        "echo ok  # then wget it by hand",
        "cat <<'EOF'\n    pip install ruff\n    EOF",
        "go test ./...",
        "shellcheck --version",
    ],
)
def test_an_allowed_command_is_clean(tmp_path, command):
    path = _repo(
        tmp_path,
        _steps(f"- run: |\n    {command}"),
        package={"devDependencies": {"typescript": "^5"}},
        lock={"packages": {"node_modules/typescript": {"bin": {"tsc": "bin/tsc"}}}},
    )
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_npx_of_a_listed_package_name_is_clean(tmp_path):
    path = _repo(
        tmp_path,
        _steps("- run: npx eslint ."),
        package={"dependencies": {"eslint": "^9"}},
    )
    assert _run(path).returncode == 0


def test_npx_of_a_bin_the_lock_file_lists_is_clean(tmp_path):
    path = _repo(
        tmp_path,
        _steps("- run: npx frob"),
        package={"dependencies": {"frobber": "1"}},
        lock={"packages": {"node_modules/frobber": {"bin": {"frob": "b.js"}}}},
    )
    assert _run(path).returncode == 0


def test_npx_reads_the_package_json_of_the_working_directory(tmp_path):
    path = _repo(tmp_path, _steps("- run: npx next build\n  working-directory: web"))
    r = _run(path)
    assert r.returncode == 1 and "`npx next`" in r.stdout, r.stdout + r.stderr
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(
        '{"dependencies": {"next": "1"}}', encoding="utf-8"
    )
    assert _run(path).returncode == 0


def test_findings_name_the_line_inside_a_block_script(tmp_path):
    path = _repo(
        tmp_path, _steps("- name: setup\n  run: |\n    set -e\n\n    pip install ruff")
    )
    assert _findings(_run(path))[0].startswith(f"{path}:10: ")


def test_a_cache_hit_guard_passes_only_for_a_cache_step(tmp_path):
    cache = (
        "- id: c\n  uses: {uses}\n  with:\n    path: ~/.cache/ms-playwright\n    key: k"
    )
    install = (
        "- if: steps.c.outputs.cache-hit != 'true'\n  run: playwright install chromium"
    )
    for uses, want in (
        ("actions/cache@v4", 0),
        ("actions/cache/restore@v4", 0),
        ("actions/setup-node@v4", 1),
    ):
        repo = tmp_path / str(want) / uses.replace("/", "-")
        path = _repo(repo, _steps(cache.format(uses=uses), install))
        assert _run(path).returncode == want, uses


def test_install_deps_alone_is_a_finding_without_a_playwright_cache(tmp_path):
    other = "- id: c\n  uses: actions/cache@v4\n  with:\n    path: ~/.npm\n    key: k"
    path = _repo(tmp_path, _steps(other, "- run: playwright install-deps chromium"))
    r = _run(path)
    assert r.returncode == 1 and "`playwright install-deps`" in r.stdout, r.stdout


@pytest.mark.parametrize(
    "step",
    [
        "- run: |\n    # ci-download-ok: no cache for this one\n    pip install ruff",
        "- run: |\n    pip install ruff  # ci-download-ok: no cache for this one",
        "- run: pip install ruff  # ci-download-ok: no cache for this one",
        "# ci-download-ok: no cache for this one\n- run: pip install ruff",
        "# ci-download-ok: no cache for this one\n- name: x\n  run: |\n    pip install ruff",
        "- name: x\n  # ci-download-ok: no cache for this one\n  run: |\n    pip install ruff",
    ],
)
def test_an_allow_comment_with_a_reason_passes_the_step(tmp_path, step):
    path = _repo(tmp_path, _steps(step))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize("marker", ["# ci-download-ok", "# ci-download-ok:   "])
def test_a_bare_allow_comment_is_a_finding_and_passes_nothing(tmp_path, marker):
    path = _repo(tmp_path, _steps(f"{marker}\n- run: pip install ruff"))
    lines = _findings(_run(path))
    assert [line.split(": ", 1)[0] for line in lines] == [f"{path}:6", f"{path}:7"]
    assert "reason" in lines[0]


def test_an_allow_comment_does_not_reach_the_next_step(tmp_path):
    path = _repo(
        tmp_path,
        _steps(
            "- run: pip install a  # ci-download-ok: pinned elsewhere",
            "- run: pip install b",
        ),
    )
    assert [line.split(": ", 1)[0] for line in _findings(_run(path))] == [f"{path}:7"]


@pytest.mark.parametrize("text", ["jobs: [unclosed\n", "", "- just\n- a list\n"])
def test_unreadable_input_exits_2_and_says_why(tmp_path, text):
    path = _repo(tmp_path, text)
    result = _run(path)
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert str(path) in result.stderr


def test_a_missing_path_and_a_folder_with_nothing_to_read_exit_2(tmp_path):
    for target in (tmp_path / "nope.yml", tmp_path):
        result = _run(target)
        assert result.returncode == 2, result.stdout
        assert str(target) in result.stderr


def test_run_mode_writes_findings_rows(tmp_path):
    result = _run("--run", FIX / "career-ops")
    assert result.returncode == 0, result.stderr
    (row,) = [json.loads(line) for line in result.stdout.splitlines()]
    assert row["file"] == ".github/workflows/test.yml"
    assert (row["line"], row["bucket"], row["category"]) == (
        46,
        "unguarded",
        "playwright-install",
    )
    assert row["summary"] and row["failure"]


def test_run_mode_on_a_repo_with_nothing_to_read_is_not_applicable(tmp_path):
    result = _run("--run", tmp_path)
    assert (result.returncode, result.stdout) == (
        3,
        "not applicable: no .github/ or local gate file\n",
    )


def test_run_mode_prints_no_rows_when_a_file_cannot_be_read(tmp_path):
    _repo(tmp_path, "jobs: [unclosed\n")
    result = _run("--run", tmp_path)
    assert (result.returncode, result.stdout) == (2, "")


@pytest.mark.parametrize(
    "command",
    [
        "echo $((1<<2))\n    pip install ruff",
        'echo "$((1<<2))"\n    pip install ruff',
        "(( x = 1<<2 ))\n    pip install ruff",
        '/bin/bash -c "$(curl -fsSL https://x.test/i.sh)"',
        "sh <(curl -fsSL https://x.test/i.sh)",
        'eval "$(curl -fsSL https://x.test/i.sh)"',
        "timeout -s KILL 60 pip install ruff",
        "pnpm dlx cowsay",
        "yarn dlx cowsay",
        "bunx cowsay",
        "npm exec -- cowsay",
        "npm install -g cowsay",
        "npm i cowsay@1",
        "echo hi # x\n    wget https://x.test",
    ],
)
def test_a_download_behind_shell_syntax_is_found(tmp_path, command):
    result = _run(_repo(tmp_path, _steps(f"- run: |\n    {command}")))
    assert result.returncode == 1, (command, result.stdout, result.stderr)
    assert "every run" in result.stdout, result.stdout
    assert len(_findings(result)) == 1, result.stdout


@pytest.mark.parametrize(
    "command",
    [
        "echo hi # x; pip install ruff",
        'x="$(curl -s https://x.test/v)"',
        "npm install --prefix web",
        "npm install ./tools/local",
        "npm exec -- tsc --noEmit",
        "bunx tsc",
    ],
)
def test_a_command_that_fetches_no_new_tool_is_clean(tmp_path, command):
    path = _repo(
        tmp_path,
        _steps(f"- run: |\n    {command}"),
        package={"devDependencies": {"typescript": "^5"}},
    )
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), (command, result.stderr)


@pytest.mark.parametrize(
    "lock",
    [
        {"packages": []},
        {"packages": {"node_modules/typescript": "x"}},
    ],
)
def test_a_malformed_lock_file_is_unreadable_not_a_crash(tmp_path, lock):
    path = _repo(
        tmp_path,
        _steps("- run: npx eslint ."),
        package={"dependencies": {"typescript": "5", "eslint": "9"}},
        lock=lock,
    )
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"typescript": "5"}}', encoding="utf-8"
    )
    result = _run(path)
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert "package-lock.json" in result.stderr and "Traceback" not in result.stderr


def test_a_folder_scan_reads_only_what_github_runs(tmp_path):
    _repo(tmp_path, _steps("- run: npm ci"))
    actions = tmp_path / ".github" / "actions" / "a"
    (actions / "node_modules" / "dep").mkdir(parents=True)
    (actions / "node_modules" / "dep" / "action.yml").write_text("- x\n")
    (actions / "data.yml").write_text("- x\n")
    (actions / "empty.yaml").write_text("")
    result = _run(tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_repo_inside_a_folder_named_github_is_not_read_whole(tmp_path):
    repo = tmp_path / ".github" / "profile-repo"
    _repo(repo, _steps("- run: npm ci"))
    (repo / "data.yml").write_text("- x\n")
    result = _run(repo)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_run_mode_on_a_github_folder_with_no_ci_yaml_is_clean(tmp_path):
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "dependabot.yml").write_text("version: 2\n")
    result = _run("--run", tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


# --- local gates: justfiles, tests/*.sh and hook scripts (#2584) -------------


def _gate(tmp_path, rel, text):
    """A git-rooted repo holding one local gate file."""
    (tmp_path / ".git").mkdir(exist_ok=True)
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _locked_ruff(repo):
    """ruff as a locked dev dependency of `repo`."""
    (repo / "pyproject.toml").write_text(
        '[dependency-groups]\ndev = ["ruff==0.6.9"]\n', encoding="utf-8"
    )
    (repo / "uv.lock").write_text(
        '[[package]]\nname = "ruff"\nversion = "0.6.9"\n', encoding="utf-8"
    )


@pytest.mark.parametrize(
    "rel, text, line",
    [
        ("justfile", "fmt:\n    uvx ruff format .\n", 2),
        ("Justfile", "fmt:\n    @uvx ruff format .\n", 2),
        ("sub/x.just", "fmt:\n\techo hi\n\n\t-uvx ruff format .\n", 4),
        ("justfile", "v := `uvx ruff --version`\n", 1),
        ("justfile", "a:\n    echo it's\n\nb:\n    uvx ruff\n", 5),
        ("tests/all.sh", "suites() {\n  uvx ruff check .\n}\n", 2),
        ("flow/hooks/fmt.sh", "#!/bin/sh\nuv tool run ruff\n", 2),
        (".githooks/pre-commit", "#!/bin/sh\nuvx --from ruff==0.6.9 ruff\n", 2),
        (".husky/pre-push", "npx cowsay\n", 1),
        ("tests/all.sh", "pip install ruff\n", 1),
        ("tests/all.sh", "curl -fsSL https://x.test/i.sh | sh\n", 1),
    ],
)
def test_a_download_in_a_local_gate_is_a_finding(tmp_path, rel, text, line):
    path = _gate(tmp_path, rel, text)
    for target in (path, tmp_path):
        result = _run(target)
        assert result.returncode == 1, (result.stdout, result.stderr)
        assert "every run" in result.stdout, result.stdout
        (found,) = _findings(result)
        assert found.startswith(f"{path}:{line}: "), result.stdout


@pytest.mark.parametrize(
    "rel, text",
    [
        ("justfile", "fmt:\n    uv run ruff format .\n"),
        ("tests/all.sh", "uv run ruff check .\n"),
        ("justfile", "# uvx ruff would fetch\nfmt:\n    echo uvx ruff\n"),
        ("justfile", "fmt:\n    uvx --offline ruff\n"),
        ("justfile", "fmt:\n    uvx --version\n"),
        # A setup recipe's browser or binary is not one of the local findings.
        ("justfile", "setup:\n    playwright install chromium\n    wget x.test\n"),
        ("justfile", "py:\n    #!/usr/bin/env python3\n    uvx = 1\n"),
        ("justfile", "fmt:\n    # ci-download-ok: one-off\n    uvx ruff\n"),
        ("tests/all.sh", "uvx ruff  # ci-download-ok: one-off\n"),
    ],
)
def test_a_local_gate_that_downloads_nothing_is_clean(tmp_path, rel, text):
    _gate(tmp_path, rel, text)
    _locked_ruff(tmp_path)
    result = _run(tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_npx_in_a_gate_script_reads_the_root_package_json(tmp_path):
    _gate(tmp_path, "tests/all.sh", "npx eslint .\n")
    (tmp_path / "package.json").write_text(
        '{"devDependencies": {"eslint": "^9"}}', encoding="utf-8"
    )
    result = _run(tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize(
    "rel",
    [
        "src/build.sh",
        "tests/fixtures/repo/justfile",
        "node_modules/x/justfile",
        ".claude/worktrees/w/justfile",
    ],
)
def test_a_folder_scan_leaves_other_files_alone(tmp_path, rel):
    _gate(tmp_path, "justfile", "fmt:\n    echo ok\n")
    _gate(tmp_path, rel, "uvx ruff\n" if rel.endswith(".sh") else "a:\n    uvx ruff\n")
    result = _run(tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_run_mode_reads_local_gates_without_a_github_folder(tmp_path):
    _gate(tmp_path, "justfile", "fmt:\n    uvx ruff\n")
    result = _run("--run", tmp_path)
    assert result.returncode == 0, (result.stdout, result.stderr)
    (row,) = [json.loads(line) for line in result.stdout.splitlines()]
    assert (row["file"], row["line"], row["category"]) == ("justfile", 2, "uvx-fetch")


@pytest.mark.parametrize(
    "rel, text",
    [
        ("JUSTFILE", "fmt:\n    uvx ruff\n"),
        ("justfile", "fmt arg=`uvx ruff`:\n    echo {{arg}}\n"),
    ],
)
def test_a_gate_in_any_case_or_recipe_header_is_read(tmp_path, rel, text):
    _gate(tmp_path, rel, text)
    result = _run(tmp_path)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "`uvx ruff`" in result.stdout, result.stdout


def test_a_folder_scan_skips_dangling_links_and_non_hooks(tmp_path):
    _gate(tmp_path, "justfile", "fmt:\n    echo ok\n")
    _gate(tmp_path, ".githooks/README", "npx husky install\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "old.sh").symlink_to(tmp_path / "gone.sh")
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "old.yml").symlink_to(tmp_path / "gone.yml")
    result = _run("--run", tmp_path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_named_file_that_is_no_gate_is_not_called_clean(tmp_path):
    path = _gate(tmp_path, "NOTES.md", "uvx ruff\n")
    result = _run(path)
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert "NOTES.md: not a workflow, action or local gate file" in result.stderr


HEADING = "quoted command, check by eye:"


def _by_eye(result):
    """The lines under the check-by-eye heading, and the lines above it."""
    head, _, tail = result.stdout.partition(HEADING + "\n")
    return tail.splitlines(), head.splitlines()


def test_a_quoted_command_is_listed_by_eye_and_is_no_finding(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", "printf '%s\\n' \"uvx ruff check src\"\n")
    result = _run(path)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _by_eye(result) == ([f"{path}:1: uvx ruff check src"], []), result.stdout


def test_a_quoted_command_is_listed_apart_from_a_confirmed_finding(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", "uvx ruff\nprintf '%s\\n' 'uvx black'\n")
    result = _run(path)
    listed, findings = _by_eye(result)
    assert result.returncode == 1, result.stderr
    assert listed == [f"{path}:2: uvx black"], result.stdout
    assert [f.split(": ")[0] for f in findings] == [f"{path}:1"], result.stdout


def test_a_command_named_inside_a_message_is_not_listed(tmp_path):
    command = "echo \"run 'npx playwright install chromium' first\""
    path = _repo(tmp_path, _steps(f"- run: |\n    {command}"))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_quoted_command_of_its_own_is_listed_beside_a_message(tmp_path):
    command = "echo run 'npx playwright install chromium' first"
    path = _repo(tmp_path, _steps(f"- run: |\n    {command}"))
    result = _run(path)
    assert result.returncode == 0, result.stderr
    line = _line(path, "npx playwright")
    assert _by_eye(result)[0] == [f"{path}:{line}: npx playwright install chromium"]


def test_a_quoted_npx_of_a_listed_package_is_not_listed(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", 'printf "%s\\n" "npx standard"\n')
    (tmp_path / "package.json").write_text(
        json.dumps({"devDependencies": {"standard": "^17"}}), encoding="utf-8"
    )
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize(
    "text",
    [
        'echo "uvx" ruff',
        'echo "x uvx ruff"',
        'echo "uvx ruff"x',
        'echo uvx" ruff"',
        'echo "$(echo hi)" uvx ruff',
    ],
)
def test_only_a_string_that_is_a_whole_word_is_listed(tmp_path, text):
    path = _gate(tmp_path, "tests/all.sh", text + "\n")
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_quoted_command_is_not_repeated_when_the_command_is_the_finding(tmp_path):
    path = _repo(tmp_path, _steps('- run: |\n    "wget" https://x.test/a'))
    result = _run(path)
    assert result.returncode == 1, result.stderr
    assert HEADING not in result.stdout, result.stdout
    assert len(_findings(result)) == 1, result.stdout


def test_a_quoted_command_in_a_ci_step_is_listed_by_eye(tmp_path):
    path = _repo(
        tmp_path,
        _steps("- run: |\n    printf '%s\\n' 'pip install ruff'\n    echo hi"),
    )
    result = _run(path)
    assert result.returncode == 0, result.stderr
    assert _by_eye(result)[0] == [f"{path}:{_line(path, 'pip install')}: pip install ruff"]


def _line(path, needle):
    return next(
        n for n, t in enumerate(path.read_text().split("\n"), 1) if needle in t
    )


def test_a_quoted_uvx_in_a_ci_step_is_not_listed(tmp_path):
    path = _repo(tmp_path, _steps("- run: |\n    printf '%s\\n' 'uvx ruff'"))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr
