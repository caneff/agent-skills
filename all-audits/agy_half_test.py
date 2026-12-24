"""The second opinion (#2479): `driver.py sweep --second-opinion` run as a
subprocess with the fake `claude` and the fake `agy` on PATH. Every test runs
under a temporary HOME holding a fake agy token file, unless it is the
logged-out test."""

import json
from pathlib import Path

import agy_audit
import agy_half
import agy_session
import index
import pytest
from driver_testlib import _git_init_tracking, _mkdirs, _sweep_with_fake_claude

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
    # A command needing confirmation ends a headless `agy` turn with no manifest:
    # live check of 2026-12-13, a refused `rm -rf .venv` ended `test-audit`.
    for line in (
        "Start no `claude` process.",
        "fan its shards out with your own subagent tool",
        "wait for every subagent before you write the manifest",
        "run no command that asks for confirmation",
    ):
        assert Path(agy_prompts).read_text().count(line) == 2, line
        assert line not in Path(claude_prompts).read_text(), line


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


@pytest.mark.parametrize(
    "said, env, status, reason",
    [
        (["read_file"], {"FAKE_AGY_NOOP": "1"}, "failed", "denied: read_file"),
        (
            ["mcp", "read_file"],
            {"FAKE_AGY_NOOP": "1"},
            "failed",
            "denied: mcp, read_file",
        ),
        ([], {"FAKE_AGY_NOOP": "1"}, "failed", "no manifest"),
        (["read_file"], {}, "done", ""),
    ],
)
def test_a_denied_action_is_the_reason_only_when_no_manifest_was_written(
    tmp_path, said, env, status, reason
):
    answer = {"status": "SUCCESS", "denied_actions": [{"action": a} for a in said]}
    r, _, out = _sweep(tmp_path, "dead-code", FAKE_AGY_SAYS=json.dumps(answer), **env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _outcomes(out)["dead-code"] == {"status": status, "reason": reason}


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
    assert index.scan_mutation(str(Path(out, "collection"))).modules == []


def test_a_failing_claude_audit_still_exits_1_and_an_all_failing_agy_half_exits_0(
    tmp_path,
):
    r, _, _ = _sweep(tmp_path, "duplication", FAKE_AGY_NOOP="1")
    assert r.returncode == 1 and "FAILED audits: duplication" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    (tmp_path / "again").mkdir()
    r, _, _ = _sweep(tmp_path / "again", "dead-code", FAKE_AGY_EXIT="1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_agy_pool_and_timeout_are_validated_like_sweep_jobs(tmp_path):
    for var in ("SWEEP_AGY_JOBS", "SWEEP_AGY_TIMEOUT"):
        (tmp_path / var).mkdir()
        r, _, out = _sweep(tmp_path / var, "dead-code", **{var: "0"})
        assert r.returncode == 2 and f"{var} must be a positive integer" in r.stderr
        assert not Path(out).exists()


# The outcomes file across reruns, the collect step, and the crash guard (#2476).


def test_a_rerun_of_one_audit_keeps_the_other_audits_agy_cells(tmp_path):
    r, tmp, out = _sweep(tmp_path, "dead-code,mechanism-audit")
    assert r.returncode == 0, r.stdout + r.stderr
    r = _sweep_with_fake_claude(
        tmp,
        str(tmp_path / "cache_dir"),
        str(tmp_path / "bin_dir"),
        "dead-code",
        ("--second-opinion",),
        HOME=_home(tmp_path),
        FAKE_AGY_EXIT="3",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    got = {n: o["status"] for n, o in _outcomes(out).items()}
    assert got == {"dead-code": "failed", "mechanism-audit": "done"}, "this run wins"
    assert Path(out, "collection", "agy", "mechanism-audit", "report.html").is_file()
    assert 'href="agy/mechanism-audit/report.html"' in _index(out)


def _outcome_of(status, reason=""):
    return {"status": status, "reason": reason}


def _collect(tmp_path, outcomes, collect_one):
    collection = tmp_path / "collection"
    return collection, agy_half.collect(
        str(tmp_path / "manifests"), str(collection), outcomes, collect_one
    )


def test_collect_removes_a_failed_audits_report_from_an_earlier_sweep(tmp_path):
    old = tmp_path / "collection" / "agy" / "a"
    old.mkdir(parents=True)
    (old / "report.html").write_text("old")
    _, cells = _collect(
        tmp_path, {"a": _outcome_of(agy_half.FAILED, "x")}, lambda *_: ""
    )
    assert not old.exists() and cells["a"][0] == ""


def test_collect_turns_a_report_it_cannot_collect_into_a_failure(tmp_path):
    def collect_one(manifests, name, collection, dest):
        Path(collection, dest).mkdir()  # half a report, then the reader gives up
        return "manifest unreadable"

    collection, cells = _collect(
        tmp_path, {"a": _outcome_of(agy_half.DONE)}, collect_one
    )
    stored = json.loads((collection / "agy" / "outcomes.json").read_text())
    assert stored["a"] == _outcome_of(agy_half.FAILED, "manifest unreadable")
    assert not (collection / "agy" / "a").exists()
    assert cells["a"] == ("", "manifest unreadable")


def test_a_crashed_agy_launch_is_that_rows_reason_and_the_sweep_exits_0(tmp_path):
    hook = tmp_path / "hook"
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(
        f"import sys\nsys.path.insert(0, {str(HERE.parent / 'common')!r})\n"
        "import agy_audit\n"
        "def audit(*a, **k):\n    raise RuntimeError('boom')\n"
        "agy_audit.audit = audit\n"
    )
    r, _, out = _sweep(tmp_path, "dead-code", PYTHONPATH=str(hook))
    assert r.returncode == 0, r.stdout + r.stderr
    reason = "second opinion crashed: RuntimeError: boom"
    assert _outcomes(out)["dead-code"] == {"status": "failed", "reason": reason}
    assert reason in _index(out)


def test_a_run_that_bypassed_the_sandbox_is_failed_by_that_name(tmp_path):
    r, _, out = _sweep(tmp_path, "dead-code", FAKE_AGY_BYPASS="1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _outcomes(out)["dead-code"] == {
        "status": "failed",
        "reason": "bypassed the sandbox (BypassSandbox on 1 `run_command` calls)",
    }
    assert not Path(out, "collection", "agy", "dead-code").exists()


def test_a_bypass_is_reported_beside_the_denied_action(tmp_path):
    answer = {"denied_actions": [{"action": "mcp"}]}
    r, _, out = _sweep(
        tmp_path,
        "dead-code",
        FAKE_AGY_BYPASS="1",
        FAKE_AGY_NOOP="1",
        FAKE_AGY_SAYS=json.dumps(answer),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert _outcomes(out)["dead-code"]["reason"] == (
        "denied: mcp; bypassed the sandbox (BypassSandbox on 1 `run_command` calls)"
    )


def test_a_run_with_no_transcript_is_failed_as_not_checked(tmp_path):
    r, _, out = _sweep(tmp_path, "dead-code", FAKE_AGY_NO_TRANSCRIPT="1")
    assert r.returncode == 0, r.stdout + r.stderr
    outcome = _outcomes(out)["dead-code"]
    assert outcome["status"] == "failed", outcome
    assert outcome["reason"].startswith("sandbox bypass not checked: cannot check ")


def test_a_quota_refusal_that_also_bypassed_still_stops_the_queue(tmp_path):
    r, _, out = _sweep(
        tmp_path,
        "dead-code,mechanism-audit,performance",
        FAKE_AGY_QUOTA="1",
        FAKE_AGY_BYPASS="1",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    statuses = sorted(o["status"] for o in _outcomes(out).values())
    assert statuses == ["failed", "skipped", "skipped"]


def test_the_agy_prompt_forbids_bypassing_the_sandbox(tmp_path):
    prompts = tmp_path / "prompts"
    r, _, _ = _sweep(tmp_path, "dead-code", FAKE_AGY_PROMPTS=str(prompts))
    assert r.returncode == 0, r.stdout + r.stderr
    sent = " ".join(prompts.read_text().split())
    assert "Never set `BypassSandbox`" in sent
    assert "fails at sandbox setup" in sent
    assert "cannot write `/tmp`" not in sent


def test_a_run_whose_agy_never_started_says_nothing_about_a_bypass(tmp_path):
    settings = tmp_path / "agyhome" / agy_audit.USER_SETTINGS
    settings.parent.mkdir(parents=True)
    settings.write_text("{not json")
    starts = str(tmp_path / "starts")
    r, _, out = _sweep(tmp_path, "dead-code", FAKE_AGY_STARTS=starts)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(starts) == []
    reason = _outcomes(out)["dead-code"]["reason"]
    assert reason.startswith("cannot read ") and "bypass" not in reason, reason


def test_a_stored_legacy_reused_outcome_still_links_its_report(tmp_path):
    """An `outcomes.json` an earlier sweep wrote says `reused` for a cached
    report: it stays readable though nothing writes it any more (#3219)."""
    root = tmp_path / "agy"
    (root / "domain-drift").mkdir(parents=True)
    (root / "domain-drift" / "report.html").write_text("<html></html>")
    outcome = {"status": "reused", "reason": "unchanged since abcd1234"}
    cells = agy_half._cells(root, {"domain-drift": outcome})
    assert cells["domain-drift"][0] == "agy/domain-drift/report.html"
