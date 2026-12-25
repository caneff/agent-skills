"""A sweep on `agy` alone (#2932): `driver.py` run as a subprocess with the fake
`agy` on PATH and a `claude` that fails the test on any call, under a temporary
HOME holding a fake agy token."""

import json
import os
import subprocess
import sys
from pathlib import Path

import agy_session
import driver_testlib
import pytest
from driver_testlib import (
    DRIVER,
    _bodies,
    _mkdirs,
    _multi,
    _multi_fixture,
    _mutation_repo,
)

HERE = Path(__file__).absolute().parent


class Box:
    """A tmp repo, a bin dir whose `claude` records and fails every call, and
    the env the driver runs in."""

    def __init__(self, tmp_path, token=True):
        self.tmp, self.bin = _mkdirs(tmp_path, "tmp", "bin")
        self.out = str(Path(self.tmp, "out"))
        self.called = tmp_path / "claude-called"
        claude = Path(self.bin, "claude")
        claude.write_text(f'#!/bin/sh\necho "$@" >>{self.called}\nexit 1\n')
        claude.chmod(0o755)
        Path(self.bin, "agy").symlink_to(HERE / "fake_agy_fixture.sh")
        Path(self.bin, "gh").symlink_to(HERE / "fake_gh_fixture.sh")
        Path(self.bin, "uv").write_text("#!/bin/sh\nexit 0\n")
        Path(self.bin, "uv").chmod(0o755)
        home = tmp_path / "agyhome"
        home.mkdir()
        if token:
            path = home / agy_session.TOKEN
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"token": {"refresh_token": "r-token"}}))
        self.starts = tmp_path / "starts"
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(home),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "AUDITS_NO_OPEN": "1",
            "AUDITS_NO_SYNTH": "1",
            "SWEEP_AGY_QUOTA_BACKOFF": "0",  # no real half hour after a quota stop
            "FAKE_AGY_STARTS": str(self.starts),
        }

    def drive(self, *args, **env):
        return subprocess.run(
            [sys.executable, str(DRIVER), *args],
            capture_output=True,
            text=True,
            env={**self.env, **env},
        )

    def sweep(self, only="dead-code", *args, **env):
        return self.drive(
            "sweep", self.tmp, "--only", only, "--out", self.out, *args, **env
        )

    def index(self):
        return Path(self.out, "collection", "index.html").read_text()

    def agy_starts(self):
        return self.starts.read_text().splitlines() if self.starts.exists() else []


def _ok(r, box):
    assert not box.called.exists(), box.called.read_text() + r.stdout + r.stderr
    assert r.returncode == 0, r.stdout + r.stderr


def test_backend_agy_runs_every_audit_on_agy_and_no_claude(tmp_path):
    box = Box(tmp_path)
    r = box.sweep("dead-code,mechanism-audit", "--backend", "agy")
    _ok(r, box)
    assert sorted(box.agy_starts()) == sorted(
        [f"/dead-code {box.tmp}", f"/mechanism-audit {box.tmp}"]
    )
    for name in ("dead-code", "mechanism-audit"):
        assert Path(box.out, "collection", name, "report.html").is_file()
        assert f'href="{name}/report.html"' in box.index()
    assert "Run on agy: dead-code, mechanism-audit" in box.index()
    assert not Path(box.out, "collection", "agy").exists()
    assert "Second opinion" not in box.index()


@pytest.mark.parametrize(
    "marks",
    [
        {"CLAUDECODE": ""},  # a bare terminal
        {"ANTIGRAVITY_AGENT": "1"},  # agy started from a Claude Code session
    ],
)
def test_without_a_flag_a_caller_that_is_not_claude_code_runs_on_agy(tmp_path, marks):
    box = Box(tmp_path)
    r = box.sweep(**marks)
    _ok(r, box)
    assert box.agy_starts() == [f"/dead-code {box.tmp}"]


def test_backend_claude_runs_claude_from_any_caller(tmp_path):
    box = Box(tmp_path)
    r = box.sweep("dead-code", "--backend", "claude", ANTIGRAVITY_AGENT="1")
    assert box.called.exists(), r.stdout + r.stderr
    assert box.agy_starts() == []


@pytest.mark.parametrize(
    "token, env, reason",
    [
        (False, {}, "agy not logged in"),
        (True, {"FAKE_AGY_QUOTA": "1"}, "agy quota reached"),
    ],
)
def test_an_agy_that_cannot_run_fails_the_sweep_with_why(tmp_path, token, env, reason):
    box = Box(tmp_path, token)
    r = box.sweep("dead-code", "--backend", "agy", **env)
    assert r.returncode == 1 and not box.called.exists(), r.stdout + r.stderr
    assert "FAILED audits: dead-code" in r.stderr
    assert reason in r.stdout and reason in box.index(), r.stdout
    # a quota stop is run again, twice, before it is the audit's failure (#3199)
    starts = box.agy_starts()
    assert len(starts) == (3 if token else 0)
    if token:  # the first start is the audit, each rerun resumes it
        assert starts[0] == f"/dead-code {box.tmp}"
        assert all(s.startswith("The Gemini quota") for s in starts[1:])


def test_a_third_quota_stop_fails_each_audit_and_skips_none(tmp_path):
    box = Box(tmp_path)
    r = box.sweep(
        "dead-code,mechanism-audit,orphan-files",
        "--backend",
        "agy",
        FAKE_AGY_QUOTA="1",
        SWEEP_JOBS="1",
    )
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr
    assert len(box.agy_starts()) == 9  # three starts each, none skipped
    assert "skipped: agy quota reached" not in box.index()
    assert "FAILED audits: dead-code, mechanism-audit, orphan-files" in r.stderr


def test_an_audit_stopped_once_on_quota_runs_again_and_the_sweep_exits_0(tmp_path):
    box = Box(tmp_path)
    r = box.sweep(
        "dead-code",
        "--backend",
        "agy",
        FAKE_AGY_QUOTA_FIRST="1",
        FAKE_AGY_COUNTER=str(tmp_path / "counter"),
    )
    _ok(r, box)
    assert len(box.agy_starts()) == 2
    assert 'href="dead-code/report.html"' in box.index()


def _quota_once(box, **env):
    flags = Path(box.tmp, "flags")
    r = box.sweep(
        "dead-code",
        "--backend",
        "agy",
        FAKE_AGY_QUOTA_FIRST="1",
        FAKE_AGY_COUNTER=str(Path(box.tmp, "counter")),
        FAKE_AGY_FLAGS=str(flags),
        FAKE_AGY_CONVERSATIONS=str(Path(box.tmp, "conversations")),
        FAKE_AGY_PROMPTS=str(Path(box.tmp, "prompts")),
        **env,
    )
    return r, flags.read_text().splitlines(), box.agy_starts()


def test_an_audit_cut_off_on_quota_resumes_its_conversation(tmp_path):
    box = Box(tmp_path)
    r, flags, starts = _quota_once(box)
    _ok(r, box)
    assert len(flags) == 2 and "--conversation" not in flags[0]
    first, second = Path(box.tmp, "conversations").read_text().split()
    assert first == second and flags[1].endswith(f"--conversation {first}")
    assert 'Model: "pro"' in Path(box.tmp, "prompts").read_text()  # the first start's
    assert starts[0] == f"/dead-code {box.tmp}"
    assert starts[1].startswith("The Gemini quota cut this audit off")
    assert 'href="dead-code/report.html"' in box.index()  # the manifest was written


def test_a_quota_stop_whose_log_names_no_conversation_starts_afresh(tmp_path):
    box = Box(tmp_path)
    r, flags, starts = _quota_once(box, FAKE_AGY_NO_ID="1")
    assert len(starts) == 2, r.stdout
    assert not any("--conversation" in f for f in flags)
    assert starts[1] == starts[0] == f"/dead-code {box.tmp}", r.stdout


def test_an_agy_sweep_runs_one_audit_at_a_time_unless_sweep_jobs_says_more(tmp_path):
    only = "dead-code,mechanism-audit,orphan-files"
    for jobs, expected in ((None, 1), ("3", 3)):
        (tmp_path / str(jobs)).mkdir()
        box = Box(tmp_path / str(jobs))
        inflight = Path(box.tmp, "inflight")
        env = {"FAKE_AGY_INFLIGHT": str(inflight)}
        if jobs:
            env["SWEEP_JOBS"] = jobs
        _ok(box.sweep(only, "--backend", "agy", **env), box)
        counts = [int(n) for n in (inflight / "counts").read_text().split()]
        assert len(counts) == 3 and max(counts) == expected, (jobs, counts)


def test_a_failed_audit_does_not_keep_an_earlier_report_as_its_own(tmp_path):
    box = Box(tmp_path)
    _ok(box.sweep("dead-code", "--backend", "agy"), box)
    r = box.sweep("dead-code", "--backend", "agy", FAKE_AGY_QUOTA="1")
    assert r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr
    assert 'href="dead-code/report.html"' not in box.index()


def test_second_opinion_is_refused_without_a_second_backend(tmp_path):
    box = Box(tmp_path)
    r = box.sweep("dead-code", "--backend", "agy", "--second-opinion")
    assert r.returncode == 2 and "--second-opinion" in r.stderr, r.stderr
    assert box.agy_starts() == [] and not box.called.exists()


@pytest.mark.parametrize(
    "answer, shown",
    [
        ({"FAKE_AGY_RESPONSE": "All is well here."}, "All is well here."),
        ({}, "No synthesis: `agy` returned an empty answer"),
    ],
)
def test_the_synthesis_lede_comes_from_agy_or_says_why_not(tmp_path, answer, shown):
    box = Box(tmp_path)
    r = box.sweep("dead-code", "--backend", "agy", AUDITS_NO_SYNTH="0", **answer)
    _ok(r, box)
    assert shown in box.index()
    # `index` over the same collection starts no claude either
    again = box.drive(
        "index",
        box.tmp,
        "--out",
        box.out,
        "--backend",
        "agy",
        AUDITS_NO_SYNTH="0",
        **answer,
    )
    _ok(again, box)
    assert shown in box.index() and "Run on agy: dead-code" in box.index()


def test_a_rerun_at_the_same_sha_runs_the_audit_on_agy_again(tmp_path):
    box = Box(tmp_path)
    driver_testlib._init_git_repo(box.tmp)
    Path(box.tmp, ".gitignore").write_text("out/\n")
    driver_testlib._commit_all(box.tmp, "ignore out")
    _ok(box.sweep("domain-drift", "--backend", "agy"), box)
    r = box.sweep("domain-drift", "--backend", "agy")
    _ok(r, box)
    assert "unchanged since" not in r.stdout
    assert len(box.agy_starts()) == 2
    assert 'href="domain-drift/report.html"' in box.index()


def test_an_audit_that_does_not_apply_is_not_listed_as_run_on_agy(tmp_path):
    box = Box(tmp_path)
    r = box.sweep("dead-code,polish-audit", "--backend", "agy")
    _ok(r, box)
    assert "NOT APPLICABLE" in box.index()
    assert "Run on agy: dead-code</p>" in box.index()


def test_a_quota_refusal_starts_no_further_mutation_module(tmp_path):
    box = Box(tmp_path)
    _mutation_repo(box.tmp, ["m.py", "n.py"])
    r = box.drive(
        "mutation",
        box.tmp,
        "--modules",
        "m.py,n.py",
        "--out",
        box.out,
        "--backend",
        "agy",
        FAKE_AGY_QUOTA="1",
        MUTATION_JOBS="1",
    )
    assert r.returncode == 1 and not box.called.exists(), r.stdout + r.stderr
    assert box.agy_starts() == ["/mutation-audit m.py"]
    assert "skipped: agy quota reached" in r.stdout


def _multi_box(tmp_path):
    (repo,), env = _multi_fixture(str(tmp_path), ["alpha"])
    (tmp_path / "box").mkdir()
    box = Box(tmp_path / "box")
    env = {
        **env,
        "PATH": f"{box.bin}:{os.environ['PATH']}",
        "HOME": box.env["HOME"],
        "FAKE_AGY_STARTS": str(box.starts),
        "SWEEP_AGY_QUOTA_BACKOFF": "0",
        "FAKE_GH_BODIES": str(tmp_path / "bodies.log"),
    }
    return box, repo, env


def test_multi_runs_and_records_on_agy_alone(tmp_path):
    box, repo, env = _multi_box(tmp_path)
    findings = tmp_path / "f.jsonl"
    findings.write_text(json.dumps(driver_testlib._finding(1)) + "\n")
    r = _multi([repo], env, CLAUDECODE="", FAKE_AGY_FINDINGS_FILE=str(findings))
    _ok(r, box)
    assert len(box.agy_starts()) == 1
    body = _bodies(env)
    assert "unused helper number 1" in body and "- Backend: agy" in body, body


def test_a_multi_record_of_a_failed_agy_audit_says_why(tmp_path):
    box, repo, env = _multi_box(tmp_path)
    r = _multi([repo], env, "--backend", "agy", FAKE_AGY_QUOTA="1")
    assert r.returncode == 1 and not box.called.exists(), r.stdout + r.stderr
    assert "agy quota reached" in _bodies(env)
    assert "agy quota reached" in r.stdout.split("== multi-repo summary ==")[1]


@pytest.mark.parametrize("token", [True, False])
def test_mutation_prepass_and_modules_run_on_agy(tmp_path, token):
    box = Box(tmp_path, token)
    _mutation_repo(box.tmp, ["m.py"])
    findings = tmp_path / "f.jsonl"
    findings.write_text("")
    r = box.drive(
        "mutation",
        box.tmp,
        "--out",
        box.out,
        "--backend",
        "agy",
        AUDITS_NO_SYNTH="0",
        FAKE_AGY_RESPONSE="m.py",
        FAKE_AGY_FINDINGS_FILE=str(findings),
    )
    assert not box.called.exists(), r.stdout + r.stderr
    if not token:
        assert r.returncode == 1 and box.agy_starts() == [], r.stdout + r.stderr
        assert "agy not logged in" in r.stdout
        return
    assert r.returncode == 0, r.stdout + r.stderr
    assert "gave no ranking" not in r.stderr
    assert len(box.agy_starts()) == 2 and box.agy_starts()[1] == "/mutation-audit m.py"
    page = Path(box.out, "collection", "mutation", "index.html")
    assert "Run on agy: m.py" in page.read_text()
