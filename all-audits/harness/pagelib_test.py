"""Tests for the shared page shell. Two seams: the document `page()`
returns, and the assets `copy_assets()` puts on disk in a tmp dir."""

import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / ".." / ".." / "common"))
import pagelib
import shellcmd


def test_page_carries_the_head_links_and_the_given_content():
    doc = pagelib.page(
        title="All-audits index",
        kicker="All-audits sweep",
        h1="myrepo",
        lede="Everything is fine.",
        body="<h2>Reports</h2>\n",
    )
    assert doc.startswith("<!doctype html>")
    assert "<title>All-audits index</title>" in doc
    assert '<link rel="stylesheet" href="assets/base/base.css">' in doc
    assert '<link rel="stylesheet" href="assets/components/callout/callout.css">' in doc
    assert '<script src="assets/base/base.js"></script>' in doc
    assert '<p class="vt-kicker">All-audits sweep</p>' in doc
    assert "<h1>myrepo</h1>" in doc
    assert '<p class="vt-lede">Everything is fine.</p>' in doc
    assert "<h2>Reports</h2>" in doc
    assert doc.rstrip().endswith("</html>")


def test_prefix_reaches_assets_from_a_subdirectory_and_extra_css_lands():
    doc = pagelib.page(
        "Mutation sub-index",
        "",
        "",
        "",
        "<p>x</p>",
        prefix="../",
        extra_css="main { --vt-measure: 1080px; }",
    )
    assert '<link rel="stylesheet" href="../assets/base/base.css">' in doc
    assert '<script src="../assets/base/base.js"></script>' in doc
    assert "<style>\nmain { --vt-measure: 1080px; }\n</style>" in doc
    assert "vt-kicker" not in doc, "an empty kicker renders no element"
    assert "vt-lede" not in doc, "an empty lede renders no element"


def test_copy_assets_delivers_base_and_the_named_components_idempotently(tmp_path):
    for _ in range(2):
        pagelib.copy_assets(str(tmp_path))
        assert (tmp_path / "assets" / "base" / "base.css").is_file()
        assert (tmp_path / "assets" / "base" / "base.js").is_file()
        assert (
            tmp_path / "assets" / "components" / "callout" / "callout.css"
        ).is_file()
        assert not (tmp_path / "assets" / "assets").is_dir(), "assets/assets nesting"
        assert not (tmp_path / "assets" / "base" / "base").is_dir(), "base/base nesting"


def test_copy_assets_takes_the_component_list(tmp_path):
    pagelib.copy_assets(str(tmp_path), components=("callout", "chip"))
    assert (tmp_path / "assets" / "components" / "chip" / "chip.css").is_file()


GOOD = "flowchart LR\n  A[One] --> B[Two]"
PAREN_LABEL = "flowchart LR\n  A[One] -->|read_text().strip()| B[Two]"
QUOTED_LABEL = 'flowchart LR\n  A[One] -->|"read_text().strip()"| B[Two]'


def _report(tmp_path, blocks, *, with_bridge=True, card_bg=None):
    """A report beside its assets, one `vt-mermaid` per source in `blocks`."""
    pagelib.copy_assets(str(tmp_path))
    scripts = ""
    if with_bridge:
        shutil.copy(
            Path(pagelib.VISUAL_TEACH_ASSETS, "mermaid.js"), tmp_path / "assets"
        )
        shutil.copy(
            Path(pagelib.VISUAL_TEACH_ASSETS, "mermaid.min.js"),
            tmp_path / "assets",
        )
        scripts = '<script src="assets/mermaid.js"></script>\n'
    divs = "".join(f'<div class="vt-mermaid">\n{b}\n</div>\n' for b in blocks)
    if card_bg:
        divs = f'<div style="background: {card_bg}">\n{divs}</div>\n'
    body = divs + scripts
    path = tmp_path / "report.html"
    path.write_text(pagelib.page("t", "", "", "", body))
    return str(path)


def test_check_mermaid_passes_quoted_labels_and_names_nothing(tmp_path):
    result = pagelib.check_mermaid(_report(tmp_path, [GOOD, QUOTED_LABEL]))
    assert result == {"total": 2, "failed": []}


@pytest.mark.parametrize(
    "card_bg,expected_rgb",
    [
        ("var(--vt-paper)", "rgb(255, 255, 255)"),
        ("var(--vt-soft)", "rgb(246,246,247)"),
        ("var(--vt-accent-soft)", "rgb(237,244,255)"),
    ],
)
def test_check_mermaid_renders_inside_color_mix_cards(tmp_path, card_bg, expected_rgb):
    """Each card token sits on the page's first `.vt-mermaid` so `bgBehind(list[0])`
    normalizes it to `rgb(...)` rather than falling back to `#ffffff` or crashing."""
    path = _report(tmp_path, [GOOD], card_bg=card_bg)
    assert pagelib.check_mermaid(path) == {"total": 1, "failed": []}
    probe = (
        "(async () => {"
        "  const end = Date.now() + 10000;"
        "  while (Date.now() < end && !document.getElementById('vt-mermaid-style')) {"
        "    await new Promise(r => setTimeout(r, 50));"
        "  }"
        "  const el = document.getElementById('vt-mermaid-style');"
        "  return el ? el.textContent : null;"
        "})()"
    )
    proc = subprocess.run(
        ["shot-scraper", "javascript", path, probe],
        capture_output=True,
        text=True,
        check=True,
    )
    style_text = json.loads(proc.stdout)
    assert f"background-color:{expected_rgb} !important" in style_text


def test_check_mermaid_fails_an_empty_svg_skeleton(tmp_path):
    """Mermaid leaves an empty `<svg><g></g></svg>` when rendering crashes on an
    unsupported color format; `check_mermaid` must not treat that as clean."""
    path = _report(tmp_path, ["<svg><g></g></svg>"], with_bridge=False)
    assert pagelib.check_mermaid(path, timeout=2) == {"total": 1, "failed": [0]}


def test_check_mermaid_names_the_block_with_an_unquoted_paren_label(tmp_path):
    result = pagelib.check_mermaid(_report(tmp_path, [GOOD, PAREN_LABEL, GOOD]))
    assert result == {"total": 3, "failed": [1]}


def test_check_mermaid_fails_a_block_that_never_rendered(tmp_path):
    # No bridge script: nothing renders, and that must not read as "no errors".
    result = pagelib.check_mermaid(
        _report(tmp_path, [GOOD], with_bridge=False), timeout=2
    )
    assert result == {"total": 1, "failed": [0]}


def test_check_mermaid_cli_exits_nonzero_on_a_failed_block(tmp_path):
    bad = _report(tmp_path, [PAREN_LABEL])
    proc = subprocess.run(
        [sys.executable, pagelib.__file__, "check-mermaid", bad],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr, proc.stderr
    assert "block 1" in proc.stdout + proc.stderr


def test_check_mermaid_raises_when_it_cannot_run(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="no such report"):
        pagelib.check_mermaid(str(tmp_path / "missing.html"))
    report = _report(tmp_path, [GOOD])
    monkeypatch.setenv("PATH", str(tmp_path))  # no shot-scraper on it
    with pytest.raises(RuntimeError, match="not installed"):
        pagelib.check_mermaid(report)


def test_check_mermaid_refuses_a_path_it_cannot_load_faithfully(tmp_path):
    odd = tmp_path / "a#b"
    odd.mkdir()
    with pytest.raises(RuntimeError, match="cannot render a path"):
        pagelib.check_mermaid(_report(odd, [PAREN_LABEL]))


def test_cli_distinguishes_no_blocks_and_could_not_run_from_a_failed_block(tmp_path):
    def run(path):
        return subprocess.run(
            [sys.executable, pagelib.__file__, "check-mermaid", path],
            capture_output=True,
            text=True,
        )

    none = run(_report(tmp_path, []))
    assert none.returncode == 3 and "nothing was checked" in none.stdout
    gone = run(str(tmp_path / "missing.html"))
    assert gone.returncode == 2 and "could not run" in gone.stderr


def _stub(path, body):
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def _opener_bin(tmp_path, monkeypatch, *, wsl):
    """A PATH holding only recording openers (and a fake `wslpath` when
    `wsl`), plus a fake Chrome named by `AUDITS_CHROME`. Returns the log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "opened.txt"
    for name in ("xdg-open", "open"):
        _stub(bin_dir / name, f'echo "{name} $*" >> {log}')
    if wsl:
        _stub(bin_dir / "wslpath", 'echo "W:$2"')
    chrome = _stub(bin_dir / "chrome", f'echo "chrome $*" >> {log}')
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("AUDITS_CHROME", str(chrome))
    # These tests run from a workspace, which alone opens nothing (#2729).
    monkeypatch.setenv("AUDITS_NO_OPEN", "0")
    return log


def test_open_on_wsl_uses_the_personal_chrome_profile(tmp_path, monkeypatch):
    log = _opener_bin(tmp_path, monkeypatch, wsl=True)
    report = tmp_path / "report.html"
    report.write_text("x")
    assert pagelib.main(["pagelib.py", "open", str(report)]) == 0
    assert log.read_text() == f"chrome --profile-directory=Default W:{report}\n"


def test_open_on_wsl_without_chrome_fails_and_opens_nothing(
    tmp_path, monkeypatch, capsys
):
    log = _opener_bin(tmp_path, monkeypatch, wsl=True)
    monkeypatch.setenv("AUDITS_CHROME", str(tmp_path / "no-chrome"))
    report = tmp_path / "report.html"
    report.write_text("x")
    assert pagelib.main(["pagelib.py", "open", str(report)]) == 2
    assert not log.exists(), "no fallback to a Linux or bare opener"
    assert "no-chrome" in capsys.readouterr().err


def test_open_off_wsl_uses_the_platform_opener(tmp_path, monkeypatch):
    log = _opener_bin(tmp_path, monkeypatch, wsl=False)
    monkeypatch.setattr(pagelib.sys, "platform", "linux")
    report = tmp_path / "report.html"
    report.write_text("x")
    assert pagelib.main(["pagelib.py", "open", str(report)]) == 0
    assert log.read_text() == f"xdg-open {report}\n"


def test_open_reports_an_opener_that_fails(tmp_path, monkeypatch, capsys):
    _opener_bin(tmp_path, monkeypatch, wsl=True)
    _stub(tmp_path / "bin" / "chrome", "exit 21")
    report = tmp_path / "report.html"
    report.write_text("x")
    assert pagelib.main(["pagelib.py", "open", str(report)]) == 2
    assert "21" in capsys.readouterr().err


def test_open_does_not_wait_for_a_browser_that_stays_running(tmp_path, monkeypatch):
    _opener_bin(tmp_path, monkeypatch, wsl=True)
    done = tmp_path / "closed"
    _stub(tmp_path / "bin" / "chrome", f"/bin/sleep 3; : > {done}")
    monkeypatch.setattr(pagelib, "OPEN_WAIT", 0.2)
    report = tmp_path / "report.html"
    report.write_text("x")
    assert pagelib.main(["pagelib.py", "open", str(report)]) == 0
    assert not done.exists(), "returned while the browser was still open"


def test_open_refuses_a_missing_report(tmp_path, monkeypatch, capsys):
    log = _opener_bin(tmp_path, monkeypatch, wsl=True)
    assert pagelib.main(["pagelib.py", "open", str(tmp_path / "gone.html")]) == 2
    assert not log.exists()
    assert "no such report" in capsys.readouterr().err


def _unset_run(tmp_path, monkeypatch, *, cwd, entrypoint="cli"):
    """A run from `cwd` with AUDITS_NO_OPEN unset; returns (opener log, report)."""
    log = _opener_bin(tmp_path, monkeypatch, wsl=True)
    monkeypatch.delenv("AUDITS_NO_OPEN")
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", entrypoint)
    where = tmp_path / cwd
    where.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(where)
    report = tmp_path / "report.html"
    report.write_text("x")
    return log, str(report)


@pytest.mark.parametrize(
    "cwd",
    [
        "repo/.claude/worktrees/implement-7",
        "repo/.claude/worktrees/implement-7/.scratch",
    ],
)
def test_a_run_from_a_workspace_opens_nothing(tmp_path, monkeypatch, capsys, cwd):
    log, report = _unset_run(tmp_path, monkeypatch, cwd=cwd)
    assert pagelib.main(["pagelib.py", "open", report]) == 2
    assert not log.exists(), "a worker's run opened the page"
    err = capsys.readouterr().err
    assert report in err and "AUDITS_NO_OPEN=0" in err


def test_a_headless_session_opens_nothing(tmp_path, monkeypatch):
    log, report = _unset_run(tmp_path, monkeypatch, cwd="repo", entrypoint="sdk-cli")
    assert pagelib.main(["pagelib.py", "open", report]) == 2
    assert not log.exists(), "a headless run opened the page"


@pytest.mark.parametrize("cwd", ["repo/worktrees", "repo/.claude/agents"])
def test_the_owners_own_run_still_opens(tmp_path, monkeypatch, cwd):
    log, report = _unset_run(tmp_path, monkeypatch, cwd=cwd)
    assert pagelib.main(["pagelib.py", "open", report]) == 0
    assert log.read_text().startswith("chrome ")


def test_audits_no_open_0_opens_from_a_workspace(tmp_path, monkeypatch):
    log, report = _unset_run(tmp_path, monkeypatch, cwd="r/.claude/worktrees/w")
    monkeypatch.setenv("AUDITS_NO_OPEN", "0")
    assert pagelib.main(["pagelib.py", "open", report]) == 0
    assert log.read_text().startswith("chrome ")


@pytest.mark.parametrize("setting", ["1", "true"])
def test_any_other_setting_opens_nothing_anywhere(
    tmp_path, monkeypatch, capsys, setting
):
    log, report = _unset_run(tmp_path, monkeypatch, cwd="repo")
    monkeypatch.setenv("AUDITS_NO_OPEN", setting)
    assert pagelib.main(["pagelib.py", "open", report]) == 2
    assert not log.exists()
    assert f"AUDITS_NO_OPEN={setting}" in capsys.readouterr().err


@pytest.fixture
def own_git_config(tmp_path, monkeypatch):
    """No git config or global ignore file of this machine reaches the test."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=shellcmd.scrubbed_env(),
    ).stdout


def _repo(path, gitignore=None):
    path.mkdir()
    _git(path, "init", "-q")
    if gitignore is not None:
        (path / ".gitignore").write_text(gitignore)
    return path


def _report_dir(capsys, *args):
    code = pagelib.main(["pagelib.py", "report-dir", *args])
    got = capsys.readouterr()
    return code, got.out.strip(), got.err


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_is_under_the_workspace_scratch(tmp_path, capsys):
    repo = _repo(tmp_path / "repo", gitignore=".scratch/\n")
    (repo / "sub").mkdir()
    code, out, _ = _report_dir(capsys, "dead-code", str(repo / "sub"))
    assert code == 0
    made = Path(out)
    assert made.is_dir() and made.parent == repo / ".scratch"
    assert re.fullmatch(r"dead-code-\d{8}-\d{6}", made.name), made.name
    exclude = repo / ".git" / "info" / "exclude"
    assert ".scratch" not in exclude.read_text(), "already ignored: nothing added"


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_ignores_scratch_locally_when_the_repo_does_not(tmp_path, capsys):
    repo = _repo(tmp_path / "repo")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text("*.bak")  # no trailing newline: the entry needs its own line
    code, out, _ = _report_dir(capsys, "dead-code", str(repo))
    assert code == 0
    (Path(out) / "report.html").write_text("x")
    assert _git(repo, "status", "--porcelain") == ""
    assert exclude.read_text() == "*.bak\n/.scratch/\n"
    assert not (repo / ".gitignore").exists(), "no tracked file is edited"


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_twice_in_one_second_gives_two_folders(
    tmp_path, capsys, monkeypatch
):
    class Frozen(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 5, 1, 2, 3, tzinfo=tz)

    monkeypatch.setattr(pagelib.datetime, "datetime", Frozen)
    repo = _repo(tmp_path / "repo", gitignore=".scratch/\n")
    names = [
        Path(_report_dir(capsys, "dead-code", str(repo))[1]).name for _ in range(2)
    ]
    assert names == ["dead-code-20261205-010203", "dead-code-20261205-010203-2"]


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_fails_when_scratch_cannot_be_ignored(tmp_path, capsys):
    repo = _repo(tmp_path / "repo", gitignore="!.scratch/\n!.scratch/**\n")
    code, out, err = _report_dir(capsys, "dead-code", str(repo))
    assert code == 2 and out == ""
    assert "not ignored" in err
    assert not (repo / ".scratch").exists(), "nothing is made"
    exclude = repo / ".git" / "info" / "exclude"
    assert "/.scratch/" not in exclude.read_text(), "the useless entry is taken back"


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_outside_git_uses_the_folder_given(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    plain = tmp_path / "plain"
    plain.mkdir()
    code, out, _ = _report_dir(capsys, "dead-code", str(plain))
    assert code == 0 and Path(out).parent == plain / ".scratch"


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_refuses_a_folder_that_does_not_exist(tmp_path, capsys):
    code, out, err = _report_dir(capsys, "dead-code", str(tmp_path / "gone"))
    assert code == 2 and out == "" and "no such folder" in err
    assert not (tmp_path / "gone").exists()


@pytest.mark.usefixtures("own_git_config")
def test_report_dir_does_not_read_a_broken_git_as_a_plain_folder(tmp_path, capsys):
    repo = _repo(tmp_path / "repo", gitignore=".scratch/\n")
    (repo / ".git" / "config").write_text("[broken\n")
    code, out, _ = _report_dir(capsys, "dead-code", str(repo))
    assert code == 2 and out == ""
    assert not (repo / ".scratch").exists()
