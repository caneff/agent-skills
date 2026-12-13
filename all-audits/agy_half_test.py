"""The second opinion (#2479): `driver.py sweep --second-opinion` run as a
subprocess with the fake `claude` and the fake `agy` on PATH. Every test runs
under a temporary HOME holding a fake agy token file, unless it is the
logged-out test."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "common"))
import agy_session
import driver
from driver_test import _git_init_tracking, _mkdirs, _sweep_with_fake_claude

HERE = Path(__file__).absolute().parent


def _home(tmp_path, token=True):
    home = tmp_path / "agyhome"
    home.mkdir(exist_ok=True)
    if token:
        path = home / agy_session.TOKEN
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"token": {"refresh_token": "r-token"}}))
    return str(home)


def _sweep(tmp_path, only, flag=True, token=True, setup=None, **env):
    """Run the sweep; returns (result, repo dir, out dir)."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    Path(bin_dir, "agy").symlink_to(HERE / "fake_agy_fixture.sh")
    if setup:
        setup(tmp)
    r = _sweep_with_fake_claude(
        tmp,
        cache_dir,
        bin_dir,
        only,
        ("--second-opinion",) if flag else (),
        HOME=_home(tmp_path, token),
        **env,
    )
    return r, tmp, str(Path(tmp, "out"))


def _index(out):
    return Path(out, "collection", "index.html").read_text()


def _outcomes(out):
    return json.loads(Path(out, "collection", "agy", "outcomes.json").read_text())


def _lines(path):
    return Path(path).read_text().splitlines() if Path(path).exists() else []


def test_flag_off_starts_no_agy_and_makes_no_agy_files(tmp_path):
    starts = str(tmp_path / "starts")
    r, _, out = _sweep(tmp_path, "dead-code", flag=False, FAKE_AGY_STARTS=starts)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(starts) == []
    assert not Path(out, "collection", "agy").exists()
    assert "Second opinion" not in _index(out)


def test_flag_on_runs_each_audit_once_and_links_its_report(tmp_path):
    starts, flags = str(tmp_path / "starts"), str(tmp_path / "flags")
    agy_prompts, claude_prompts = str(tmp_path / "ap"), str(tmp_path / "cp")

    def reviews_off(tmp):  # the gemini gate has no say here
        off = Path(tmp_path, "agyhome", ".config", "agent-skills", "gemini-reviews-off")
        off.parent.mkdir(parents=True)
        off.write_text("")

    r, tmp, out = _sweep(
        tmp_path,
        "dead-code,mechanism-audit",
        setup=reviews_off,
        FAKE_AGY_STARTS=starts,
        FAKE_AGY_FLAGS=flags,
        FAKE_AGY_PROMPTS=agy_prompts,
        FAKE_CLAUDE_PROMPTS=claude_prompts,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(_lines(starts)) == sorted(
        [f"/dead-code {tmp}", f"/mechanism-audit {tmp}"]
    ), "one start each, and no `-p /usage`"
    assert all("--print-timeout 3000s" in l for l in _lines(flags)), _lines(flags)
    for name in ("dead-code", "mechanism-audit"):
        assert Path(out, "collection", "agy", name, "report.html").is_file()
        assert Path(out, "manifests", "agy", name, "manifest.json").is_file()
        assert Path(out, "logs", "agy", f"{name}.log").is_file()
        assert f'href="agy/{name}/report.html"' in _index(out)
    assert {o["status"] for o in _outcomes(out).values()} == {"done"}
    assert "Second opinion" in _index(out)
    line = "start no `claude` process or subagent"
    assert "".join(Path(agy_prompts).read_text()).count(line) == 2
    assert line not in Path(claude_prompts).read_text()


def test_a_collected_agy_report_finds_its_assets_one_folder_up(tmp_path):
    r, _, out = _sweep(tmp_path, "dead-code")
    assert r.returncode == 0, r.stdout + r.stderr
    report_dir = Path(out, "collection", "agy", "dead-code")
    assert (report_dir / ".." / "assets" / "base").is_dir()


@pytest.mark.parametrize(
    "env, reason",
    [
        ({"FAKE_AGY_NOOP": "1"}, "no manifest"),
        ({"FAKE_AGY_MISSING_REPORT": "1"}, "manifest names a missing report"),
        ({"FAKE_AGY_EXIT": "3"}, "`agy` exited 3"),
        (
            {"FAKE_AGY_SLEEP": "2", "SWEEP_AGY_TIMEOUT": "1"},
            "reached the print timeout",
        ),
    ],
)
def test_an_agy_failure_is_named_in_its_row_and_never_fails_the_sweep(
    tmp_path, env, reason
):
    r, _, out = _sweep(tmp_path, "dead-code", **env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(out, "collection", "dead-code", "report.html").is_file()
    assert not Path(out, "collection", "agy", "dead-code").exists()
    outcome = _outcomes(out)["dead-code"]
    assert outcome["status"] == "failed" and reason in outcome["reason"], outcome
    assert reason in _index(out)
    assert 'href="agy/' not in _index(out)


def test_logged_out_starts_no_agy_and_each_row_says_why(tmp_path):
    starts = str(tmp_path / "starts")
    r, _, out = _sweep(
        tmp_path, "dead-code,mechanism-audit", token=False, FAKE_AGY_STARTS=starts
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(starts) == []
    assert _index(out).count("agy not logged in") == 2
    assert {o["reason"] for o in _outcomes(out).values()} == {agy_session.NOT_LOGGED_IN}


def test_a_quota_refusal_skips_the_audits_not_yet_started(tmp_path):
    starts = str(tmp_path / "starts")
    r, tmp, out = _sweep(
        tmp_path,
        "dead-code,mechanism-audit,performance",
        FAKE_AGY_QUOTA="1",
        FAKE_AGY_STARTS=starts,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(starts) == [f"/dead-code {tmp}"]
    got = {n: (o["status"], o["reason"]) for n, o in _outcomes(out).items()}
    assert got == {
        "dead-code": ("failed", "agy quota reached"),
        "mechanism-audit": ("skipped", "skipped: agy quota reached"),
        "performance": ("skipped", "skipped: agy quota reached"),
    }


def test_a_not_applicable_audit_starts_no_agy_child_and_writes_no_report(tmp_path):
    starts = str(tmp_path / "starts")
    r, _, out = _sweep(
        tmp_path,
        "docstring-coverage,dead-code",
        setup=lambda tmp: _git_init_tracking(tmp, "app.js"),
        FAKE_AGY_STARTS=starts,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert [l.split()[0] for l in _lines(starts)] == ["/dead-code"]
    assert _outcomes(out)["docstring-coverage"] == {
        "status": "not applicable",
        "reason": "JavaScript",
    }
    assert not Path(out, "collection", "agy", "docstring-coverage").exists()
    assert not Path(out, "manifests", "agy", "docstring-coverage").exists()


def test_findings_of_both_halves_make_no_mutation_module(tmp_path):
    findings = tmp_path / "findings.jsonl"
    findings.write_text("")
    r, _, out = _sweep(
        tmp_path,
        "dead-code",
        FAKE_AGY_FINDINGS_FILE=str(findings),
        FAKE_CLAUDE_FINDINGS_FILE=str(findings),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(out, "collection", "agy", "dead-code", "findings.jsonl").is_file()
    assert driver.scan_mutation(str(Path(out, "collection"))).modules == []


def test_a_failing_claude_audit_still_exits_1_and_an_all_failing_agy_half_exits_0(
    tmp_path,
):
    r, _, _ = _sweep(tmp_path, "duplication", FAKE_AGY_NOOP="1")
    assert r.returncode == 1 and "FAILED audits: duplication" in r.stderr, r.stderr
    (tmp_path / "again").mkdir()
    r, _, _ = _sweep(tmp_path / "again", "dead-code", FAKE_AGY_EXIT="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_agy_pool_and_timeout_are_validated_like_sweep_jobs(tmp_path):
    for var in ("SWEEP_AGY_JOBS", "SWEEP_AGY_TIMEOUT"):
        (tmp_path / var).mkdir()
        r, _, out = _sweep(tmp_path / var, "dead-code", **{var: "0"})
        assert r.returncode == 2 and f"{var} must be a positive integer" in r.stderr
        assert not Path(out).exists()
