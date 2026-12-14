"""Tests for the sweep driver: mutation mode across many modules (`--all`, jobs)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import audit_run
import mutation
import mutation_run
import procs
import records
from driver_testlib import (
    DRIVER,
    _commit_all,
    _fake_openers,
    _fake_tools_env,
    _init_git_repo,
    _mkdirs,
    _mutation_no_modules,
    _mutation_repo,
    _mutation_with_fake_claude,
    _pages_opened,
    _repo_with_env_manifest,
    _run_index,
)


def _rec(sha, date):
    return {"sha": sha, "date": date}


def _cache_record(repo, tmp):
    return records.load_record(records._record_file(repo, str(Path(tmp, "all-audits"))))


def test_mutation_without_a_value_runs_the_mechanical_list_unranked_and_records(
    tmp_path,
):
    """AUDITS_NO_SYNTH=1 skips the prepass; the candidate list is mechanical,
    so the run still has targets, and each finished module is recorded."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py"])
    r = _mutation_no_modules(repo, tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        "mutation-target: m.py" in r.stdout and "mutation-target: n.py" in r.stdout
    ), r.stdout
    rec = _cache_record(repo, tmp)
    assert sorted(rec[mutation_run.MUTATION_KEY]) == ["m.py", "n.py"], rec


def test_mutation_prepass_ranks_but_never_adds_and_never_run_goes_first(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py", "o.py"])
    records.save_record(
        records._record_file(repo, str(Path(tmp, "all-audits"))),
        {
            mutation_run.MUTATION_KEY: {
                "o.py": _rec(records.head_sha(repo), "2026-10-01T00:00:00+00:00")
            }
        },
    )
    r = _mutation_no_modules(
        repo,
        tmp,
        AUDITS_NO_SYNTH="0",
        MUTATION_MAX="2",
        FAKE_CLAUDE_PREPASS="o.py\nghost.py\nn.py\nm.py",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    targets = [ln for ln in r.stdout.splitlines() if ln.startswith("mutation-target:")]
    # o.py is top-ranked but already ran and is unchanged: pushed behind
    # the never-run n.py and m.py.
    assert targets == ["mutation-target: n.py", "mutation-target: m.py"], r.stdout
    assert "1 more modules skipped" in r.stdout, r.stdout


def test_explicit_mutation_run_records_too(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    rec = _cache_record(repo, tmp)
    assert rec[mutation_run.MUTATION_KEY]["solver.py"]["sha"] == records.head_sha(repo)
    # a dotted spelling of the same module is the same key, never a second one
    again = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--modules",
            "./solver.py",
            "--out",
            str(Path(tmp, "out2")),
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp),
    )
    assert again.returncode == 0, again.stdout + again.stderr
    assert list(_cache_record(repo, tmp)[mutation_run.MUTATION_KEY]) == ["solver.py"]


def test_failed_module_is_not_recorded(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    r = _mutation_with_fake_claude(
        repo, tmp, str(Path(tmp, "out")), FAKE_CLAUDE_EXIT_MUTATION="3"
    )
    assert r.returncode != 0
    assert r.stderr.startswith("FAILED modules: solver.py"), r.stderr
    rec = _cache_record(repo, tmp)
    assert "solver.py" not in rec.get(mutation_run.MUTATION_KEY, {}), rec


def test_prepass_prompt_names_each_candidate_once_and_no_other_module(tmp_path):
    p = mutation.mutation_prepass_prompt("/r", ["a.py", "b.py"])
    assert p.count("a.py") == 1 and p.count("b.py") == 1
    assert "c.py" not in p


def test_record_mutation_keys_a_dotted_path_as_the_repo_relative_one(tmp_path):
    repo, cache = _mkdirs(tmp_path, "repo", "cache")
    _init_git_repo(repo)
    records.record_mutation(repo, "./a.py", base=cache)
    assert list(
        records.load_record(records._record_file(repo, cache))[
            mutation_run.MUTATION_KEY
        ]
    ) == ["a.py"]


def test_changed_module_runs_first_and_max_cuts_after_ordering(tmp_path):
    """Through the real run: o.py is the newest run and alphabetically last,
    but changed since its sha, so it leads; MUTATION_MAX=1 keeps only it."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py", "n.py", "o.py"])
    before = records.head_sha(repo)
    Path(repo, "o.py").write_text("x = 2\n")
    _commit_all(repo, "o changes")
    now = records.head_sha(repo)
    records.save_record(
        records._record_file(repo, str(Path(tmp, "all-audits"))),
        {
            mutation_run.MUTATION_KEY: {
                "m.py": _rec(now, "2026-10-01T00:00:00+00:00"),
                "n.py": _rec(now, "2026-09-01T00:00:00+00:00"),
                "o.py": _rec(before, "2026-10-05T00:00:00+00:00"),
            }
        },
    )
    r = _mutation_no_modules(repo, tmp, MUTATION_MAX="1")
    assert r.returncode == 0, r.stdout + r.stderr
    targets = [ln for ln in r.stdout.splitlines() if ln.startswith("mutation-target:")]
    assert targets == ["mutation-target: o.py"], r.stdout


def test_a_failed_plan_fails_the_run_not_an_empty_target_list(
    tmp_path, monkeypatch, capsys
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    monkeypatch.setenv("XDG_CACHE_HOME", tmp)

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(mutation_run, "run", boom)
    with pytest.raises(SystemExit) as e:
        mutation.mutation_mode(repo, None, str(Path(tmp, "out")))
    assert e.value.code == 1
    err = capsys.readouterr()
    assert "mutation-target probe failed" in err.err and "boom" in err.err, err.err
    assert "mutation-target:" not in err.out


def test_a_failed_prepass_is_named_and_the_run_orders_by_recency_alone(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    r = _mutation_no_modules(
        repo,
        tmp,
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_PREPASS="m.py",
        FAKE_CLAUDE_PREPASS_EXIT="1",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "mutation prepass gave no ranking (exit 1)" in r.stderr, r.stderr
    assert "mutation-target: m.py" in r.stdout


def test_mutation_estimate_names_count_jobs_and_worst_case():
    """The whole-repo run prints the module count and a cost estimate before
    it starts. A module is at most two bounded commands (mutmut run and
    results) and `jobs` modules overlap."""
    line = mutation.mutation_cost_estimate(4, jobs=2, timeout_s=3600)
    assert "4 modules" in line and "2 at a time" in line and "up to 4h" in line, line
    assert "1 module to" in mutation.mutation_cost_estimate(1, timeout_s=3600)
    assert "up to 0.5h" in mutation.mutation_cost_estimate(1, timeout_s=900.0)


def test_mutation_estimate_reads_a_decimal_timeout_like_audit_py(monkeypatch):
    monkeypatch.setenv("MUTATION_AUDIT_TIMEOUT", "90.5")
    assert "90.5s per module" in mutation.mutation_cost_estimate(1)


def _repo_with_two_tested_modules(path):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for stem in ("alpha", "beta"):
        Path(path, f"{stem}.py").write_text("def f():\n    return 1\n")
        Path(path, f"{stem}_test.py").write_text(
            f"import {stem}\n\ndef test_f():\n    assert {stem}.f() == 1\n"
        )
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "mods"], check=True, env=env
    )


def _mutation_all(repo, tmp, out, *flags, **extra_env):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--all",
            "--out",
            out,
            *flags,
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _recorded_mutation_modules(repo, tmp):
    os.environ["XDG_CACHE_HOME"], old = tmp, os.environ.get("XDG_CACHE_HOME")
    try:
        return set(
            mutation_run.recorded_runs(records.load_record(records._record_file(repo)))
        )
    finally:
        if old is None:
            del os.environ["XDG_CACHE_HOME"]
        else:
            os.environ["XDG_CACHE_HOME"] = old


def test_mutation_all_runs_every_candidate_past_the_cap_and_prints_the_estimate_once(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_MAX="1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "2 modules" in r.stdout and "skipped" not in r.stdout, r.stdout
    assert (
        "[mutation:alpha.py] done" in r.stdout and "[mutation:beta.py] done" in r.stdout
    ), r.stdout
    # The repo's own untested a.py makes the no-test filter fire: still one line.
    assert r.stdout.count("mutation-all:") == 1, r.stdout
    assert r.stdout.index("mutation-all:") < r.stdout.index("creating worktree"), (
        r.stdout
    )
    assert _recorded_mutation_modules(repo, tmp) == {"alpha.py", "beta.py"}


def test_mutation_all_skips_the_model_prepass_and_runs_in_recency_order(tmp_path):
    """A prepass ranking beta first would put it first among the never-run
    modules; whole-repo mode has no prepass, so alpha leads."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(
        repo,
        tmp,
        str(Path(tmp, "out")),
        AUDITS_NO_SYNTH="0",
        FAKE_CLAUDE_PREPASS="beta.py\nalpha.py",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.index("mutation-target: alpha.py") < r.stdout.index(
        "mutation-target: beta.py"
    ), r.stdout


def test_mutation_all_lists_an_inconclusive_module_in_the_report_never_as_clean(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    why = "mutmut run failed (exit 1)"
    r = _mutation_all(repo, tmp, out, FAKE_CLAUDE_INCONCLUSIVE=why)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"INCONCLUSIVE: {why}" in r.stdout, r.stdout
    assert _recorded_mutation_modules(repo, tmp) == set(), (
        "an INCONCLUSIVE module measured nothing and is not recorded"
    )
    idx = _run_index(out)
    assert idx.returncode == 0, idx.stdout + idx.stderr
    sub = Path(out, "collection", "mutation", "index.html").read_text()
    for module in ("alpha.py", "beta.py"):
        assert (
            f"<td>{module}</td><td>INCONCLUSIVE: {why}</td><td>—</td><td>—</td>" in sub
        ), sub
    assert "2 of 2 modules INCONCLUSIVE" in sub, sub
    top = Path(out, "collection", "index.html").read_text()
    assert "0 modules measured" in top and "2 INCONCLUSIVE" in top, top


def test_mutation_all_prompt_asks_for_the_findings_log_and_the_inconclusive_key(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(tmp, "out", "logs", "mutation-alpha.py.log").read_text()
    assert (
        '"inconclusive" key' in log
        and "findings.jsonl" in log
        and "still write the report" in log
    ), log


def test_mutation_module_prompt_forbids_opening_its_report(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")))
    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(tmp, "out", "logs", "mutation-alpha.py.log").read_text()
    assert audit_run.NO_OPEN_INSTRUCTION in log, log


def test_mutation_run_opens_one_page_and_it_is_the_index(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    opened, opener_env = _fake_openers(tmp)
    out = str(Path(tmp, "out"))
    r = _mutation_all(repo, tmp, out, **opener_env)
    assert r.returncode == 0, r.stdout + r.stderr
    index = str(Path(out, "collection", "mutation", "index.html"))
    assert _pages_opened(opened) == [index]
    assert f"index: {index}" in r.stdout, r.stdout


def test_mutation_run_with_no_module_to_mutate_still_opens_the_index(tmp_path):
    """Every target filtered out as testless: no module runs, but the no-tests
    page exists and is the one page opened."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_env_manifest(repo)
    Path(repo, "solver.py").write_text("def f():\n    return 1\n")
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", repo, "commit", "-q", "-m", "solver"], check=True, env=env
    )
    opened, opener_env = _fake_openers(tmp)
    out = str(Path(tmp, "out"))
    r = _mutation_with_fake_claude(repo, tmp, out, **opener_env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mutation:solver.py] done" not in r.stdout, r.stdout
    assert _pages_opened(opened) == [
        str(Path(out, "collection", "mutation", "index.html"))
    ], r.stdout


def test_mutation_run_does_not_rebuild_the_top_index_of_a_sweep_in_out(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    top = str(Path(out, "collection", "index.html"))
    Path(top).parent.mkdir(parents=True)
    Path(top).write_text("sweep index")
    r = _mutation_all(repo, tmp, out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(top).read_text() == "sweep index"


def test_mutation_module_answering_neither_findings_nor_inconclusive_is_a_failure(
    tmp_path,
):
    """A manifest with no `inconclusive` key and no findings.jsonl is no answer:
    a failure line, never a clean module that went unrecorded."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(repo, tmp, str(Path(tmp, "out")), FAKE_CLAUDE_NO_FINDINGS_LOG="1")
    assert r.returncode != 0, r.stdout + r.stderr
    assert (
        "FAILED: manifest has no `inconclusive` key and the report has no findings.jsonl"
        in r.stdout
    ), r.stdout
    assert _recorded_mutation_modules(repo, tmp) == set()


def test_mutation_all_stale_inconclusive_from_an_earlier_run_does_not_label_a_failure(
    tmp_path,
):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    out = str(Path(tmp, "out"))
    assert (
        _mutation_all(repo, tmp, out, FAKE_CLAUDE_INCONCLUSIVE="OLD REASON").returncode
        == 0
    )
    again = _mutation_all(repo, tmp, out, FAKE_CLAUDE_NOOP="1")
    assert again.returncode != 0, again.stdout + again.stderr
    assert again.stderr.startswith("FAILED modules: "), again.stderr
    _run_index(out)
    sub = Path(out, "collection", "mutation", "index.html").read_text()
    assert "OLD REASON" not in sub, sub


def test_mutation_modules_run_at_once_up_to_mutation_jobs(tmp_path):
    """Two modules in flight together under MUTATION_JOBS=2, one at a time
    under MUTATION_JOBS=1. The fake audit waits for another to start."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for jobs, overlapped in (("2", True), ("1", False)):
        rv = str(Path(tmp, f"rv{jobs}"))
        Path(rv).mkdir()
        r = _mutation_all(
            repo,
            tmp,
            str(Path(tmp, f"out{jobs}")),
            MUTATION_JOBS=jobs,
            FAKE_CLAUDE_RENDEZVOUS=rv,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert Path(rv, "overlap").exists() is overlapped, (
            jobs,
            r.stdout,
        )
        assert f"{jobs} at a time" in r.stdout, r.stdout
        for module in ("alpha.py", "beta.py"):
            assert f"[mutation:{module}] done" in r.stdout


def test_parallel_modules_keep_one_log_each_and_a_failed_one_is_listed(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    r = _mutation_all(
        repo,
        tmp,
        str(Path(tmp, "out")),
        MUTATION_JOBS="2",
        FAKE_CLAUDE_EXIT_MUTATION="3",
    )
    assert r.returncode != 0, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert "FAILED modules: alpha.py, beta.py" in r.stderr, r.stderr
    for module in ("alpha.py", "beta.py"):
        log = Path(tmp, "out", "logs", f"mutation-{module}.log").read_text()
        assert (
            f"/mutation-audit {module}" in log
            and f"/mutation-audit {'beta.py' if module == 'alpha.py' else 'alpha.py'}"
            not in log
        )
    assert _recorded_mutation_modules(repo, tmp) == set()


def test_mutation_jobs_must_be_a_positive_integer(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for bad in ("0", "many"):
        r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_JOBS=bad)
        assert (
            r.returncode == 2 and "MUTATION_JOBS must be a positive integer" in r.stderr
        ), r.stdout + r.stderr
        assert "creating worktree" not in r.stdout


def test_mutation_concurrency_must_be_a_positive_integer(tmp_path):
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _repo_with_two_tested_modules(repo)
    for bad in ("0", "many"):
        r = _mutation_all(repo, tmp, str(Path(tmp, "out")), MUTATION_CONCURRENCY=bad)
        assert (
            r.returncode == 2
            and "MUTATION_CONCURRENCY must be a positive integer" in r.stderr
        ), r.stdout + r.stderr
        assert "creating worktree" not in r.stdout


def test_a_failed_no_tests_probe_with_given_modules_keeps_its_cause(
    tmp_path, monkeypatch, capsys
):
    """With `--modules` the run goes on when planning fails, but the cause is
    printed and recorded, never reduced to a bare "probe failed"."""
    repo, tmp = _mkdirs(tmp_path, "repo", "tmp")
    _mutation_repo(repo, ["m.py"])
    monkeypatch.setenv("XDG_CACHE_HOME", tmp)

    def boom(*args, **kwargs):
        raise RuntimeError("boom-cause")

    monkeypatch.setattr(mutation_run, "run", boom)
    monkeypatch.setattr(
        mutation, "_guarded_mutation_module", lambda repo, module, run: None
    )
    out = str(Path(tmp, "out"))
    mutation.mutation_mode(repo, ["m.py"], out)
    assert "boom-cause" in capsys.readouterr().err
    data = json.loads(Path(out, "collection", "mutation-no-tests.json").read_text())
    assert "boom-cause" in data["error"], data
