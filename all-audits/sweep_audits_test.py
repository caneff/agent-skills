"""Tests for the sweep driver: sweep audits."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).absolute().parent / "harness"))
import audits_data
import driver
import procs
import sweep
from driver_testlib import (  # noqa: F401
    _git_init_tracking,
    _mkdirs,
    _run_driver,
    _sandboxed_home,
    _sweep_with_fake_claude,
)


def _js_repo_sweep(tmp_path, only, **extra_env):
    """A sweep of a repo whose only tracked source is `app.js`. A stray
    untracked `stray.py` sits beside it: untracked files are no evidence of
    the repo's language (#1751), so it must not make the audits applicable."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    _git_init_tracking(tmp, "app.js")
    (tmp_path / "tmp" / "stray.py").write_text("")
    starts = str(tmp_path / "starts")
    Path(starts).write_text("")
    r = _sweep_with_fake_claude(
        tmp, cache_dir, bin_dir, only, FAKE_CLAUDE_STARTS=starts, **extra_env
    )
    return tmp, r, Path(starts).read_text()


def test_an_audit_of_none_of_a_repos_languages_is_not_applicable(tmp_path):
    """#1751: docstring-coverage reads only Python (dead-code and type-tightness
    read JavaScript too, #2074, #2075). On a repo of `.js` files the sweep never
    starts it: it gets a manifest saying "not applicable: JavaScript", and the
    index shows that apart from a clean pass. The fake `claude` writes nothing
    for it, so a run that did start it would fail with "no manifest"."""
    tmp, r, started = _js_repo_sweep(tmp_path, "docstring-coverage,duplication")
    assert "[docstring-coverage] FAILED" not in r.stdout, r.stdout
    assert "/duplication" in started
    assert "/docstring-coverage" not in started, started
    manifest = json.loads(
        Path(tmp, "out", "manifests", "docstring-coverage", "manifest.json").read_text()
    )
    assert manifest["not_applicable"] == "JavaScript" and manifest["count"] == 0, (
        manifest
    )
    assert manifest["headline"] == "not applicable: JavaScript"
    index = Path(tmp, "out", "collection", "index.html").read_text()
    assert index.count("NOT APPLICABLE: JavaScript") == 1, index


def test_the_smoke_audit_is_the_first_that_starts_claude(tmp_path):
    """The smoke test proves the `-p` guard lets an audit through, so it must
    be an audit that starts `claude`: docstring-coverage comes first but is not
    applicable here, so duplication is the smoke audit."""
    _, r, _ = _js_repo_sweep(
        tmp_path, "docstring-coverage,duplication"
    )  # the fake duplication fails: no manifest
    assert "== smoke test: duplication ==" in r.stdout, r.stdout


def test_a_sweep_where_no_audit_starts_claude_claims_no_smoke_test(tmp_path):
    """Nothing started, so nothing proved the guard: no "smoke test passed"."""
    _, r, started = _js_repo_sweep(tmp_path, "docstring-coverage")
    assert r.returncode == 0, r.stdout + r.stderr
    assert started == "", started
    assert "smoke test passed" not in r.stdout and "== smoke test:" not in r.stdout, (
        r.stdout
    )
    assert "no smoke test: no planned audit starts claude" in r.stdout, r.stdout


def test_not_applicable_survives_an_index_rebuild_and_its_report_finds_its_assets(
    tmp_path,
):
    """The status lives in the collection, so `index --out` (and `load`, which
    collects the same way) still shows it rather than an empty Status that
    reads as a clean pass; the collected report links the collection's assets."""
    tmp, r, _ = _js_repo_sweep(tmp_path, "docstring-coverage")
    assert r.returncode == 0, r.stdout + r.stderr
    out = str(Path(tmp, "out"))
    rebuilt = _run_driver("index", tmp, "--out", out)
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    index = Path(out, "collection", "index.html").read_text()
    assert (
        "<td>docstring-coverage</td>" in index and "NOT APPLICABLE: JavaScript" in index
    ), index
    report_dir = str(Path(out, "collection", "docstring-coverage"))
    hrefs = re.findall(
        r'(?:href|src)="([^"]+)"',
        Path(report_dir, "report.html").read_text(),
    )
    assert hrefs and all(Path(report_dir, h).is_file() for h in hrefs), hrefs


def _load_module(name, path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mechanism_audit_is_in_the_default_sweep_and_not_the_short_one(tmp_path):
    """A default sweep plans mechanism-audit ungated and unconditionally, on
    a repo with no Python too; `--short` leaves it out (#1364)."""
    from audits_data import AUDITS, SHORT_SET

    entry = next(a for a in AUDITS if a["name"] == "mechanism-audit")
    assert (entry["gated"], entry["short"], entry["languages"]) == (False, False, [])
    assert not any("python_only" in a for a in AUDITS)
    assert "mechanism-audit" not in SHORT_SET

    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True, env=env)
    Path(repo, "app.js").write_text("export const a = 1;\n")
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    plan = sweep.plan_sweep(
        repo, list(audits_data.AUDIT_NAMES), force=False, base=cache_dir
    )
    assert "docstring-coverage" in plan.not_applicable, "setup: this repo has no Python"
    assert not {"dead-code", "type-tightness", "error-handling"} & set(
        plan.not_applicable
    ), "all three read JavaScript (#2074, #2075, #2161)"
    assert {"mechanism-audit", "error-handling"} <= set(plan.to_run)

    (py_repo,) = _mkdirs(tmp_path, "py_repo")
    subprocess.run(["git", "init", "-q", py_repo], check=True, env=env)
    Path(py_repo, "app.py").write_text("A = 1\n")
    subprocess.run(["git", "-C", py_repo, "add", "."], check=True, env=env)
    py_plan = sweep.plan_sweep(
        py_repo, list(audits_data.AUDIT_NAMES), force=True, base=cache_dir
    )
    assert set(py_plan.not_applicable) <= {"polish-audit", "ci-downloads"}, (
        "a Python repo is in every listed audit's languages; polish-audit is "
        "ruled by repo name (#2082) and ci-downloads by its .github/ folder "
        "(#2053), and this fixture has neither an origin nor that folder"
    )
    assert {"dead-code", "type-tightness", "docstring-coverage"} <= set(py_plan.to_run)
    assert "mechanism-audit" not in plan.not_applicable


def test_a_sweep_runs_mechanism_audit_over_the_seeded_fixture_and_its_findings_validate(
    tmp_path,
):
    """The three seeded rules go through the real driver with the fake
    `claude`: the audit starts, its log lands in the collection, and every
    row parses under mechanism-audit's own validation."""
    here = str(Path(__file__).absolute().parent)
    mech = str(Path(here, "..", "mechanism-audit"))
    audit = _load_module("mechanism_audit_audit", str(Path(mech, "audit.py")))
    findings_log = audit.findings_log

    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    repo = str(Path(tmp, "repo"))
    shutil.copytree(str(Path(mech, "fixtures", "sample")), repo)
    seeded = str(Path(mech, "fixtures", "findings.jsonl"))
    starts = str(Path(tmp, "starts.log"))
    r = _sweep_with_fake_claude(
        repo,
        cache_dir,
        bin_dir,
        "mechanism-audit",
        FAKE_CLAUDE_FINDINGS_FILE=seeded,
        FAKE_CLAUDE_STARTS=starts,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[mechanism-audit] done" in r.stdout, r.stdout
    assert Path(starts).read_text().startswith("/mechanism-audit "), Path(
        starts
    ).read_text()

    logs = [
        str(Path(d, f))
        for d, _, fs in os.walk(str(Path(repo, "out", "collection")))
        for f in fs
        if f == "findings.jsonl"
    ]
    assert len(logs) == 1, logs
    log = findings_log.read(logs[0])
    assert log.corrupt == [] and len(log.rows) == 3
    assert audit.validate(log.rows) == []
    assert sorted(r["category"] for r in log.rows) == [
        "has-mechanism",
        "never-reached",
        "no-mechanism",
    ]


def test_the_skill_states_the_size_of_the_audits_data_and_performance_is_long():
    """all-audits/SKILL.md names the set's size in words, in its description
    and its `## The set` heading; adding an audit to the data without that
    count leaves the skill describing a smaller set. `performance` runs suites
    and repeated timings, so it stays out of the short set (#2012)."""
    from audits_data import AUDITS, SHORT_SET

    words = {
        15: "fifteen",
        16: "sixteen",
        17: "seventeen",
        18: "eighteen",
        19: "nineteen",
        20: "twenty",
    }
    word = words[len(AUDITS)]
    skill = Path(Path(__file__).absolute().parent, "SKILL.md").read_text()
    assert f"## The set — {word} skills" in skill
    assert f"{word} audit skills in parallel" in skill
    assert "performance" not in SHORT_SET
    perf = next(a for a in AUDITS if a["name"] == "performance")
    assert perf["languages"] == [], "performance reads any language (#2012 P1a)"


def test_the_skills_sweep_launch_line_runs_with_no_time_limit():
    """#2339: all-audits/SKILL.md § Run gives the in-session launch whole.
    It starts with `job-run`, so the background-job hook does not wrap it a
    second time under the 3600 s default; it lifts that limit, raises the
    memory cap its parallel audits share (#2367); and `driver.py` accepts the
    arguments it names."""
    skill = Path(Path(__file__).absolute().parent, "SKILL.md").read_text()
    run = skill.split("\n## Run\n")[1].split("\n## ")[0]
    spans = [" ".join(s.split()) for s in re.findall(r"`([^`]+)`", run)]
    [line] = [s for s in spans if s.startswith("job-run --name all-audits-<repo> ")]
    wrapper, command = line.split(" -- ")
    assert wrapper.split()[3:] == ["--timeout", "0", "--memory", "12G"]
    env, jobs, python, script, *args = command.split()
    assert (env, jobs, python) == ("env", "SWEEP_JOBS=<k>", "python3")
    assert script == "~/.agents/skills/all-audits/driver.py"
    assert args == ["sweep", "[--short]", "<repo>"]
    parsed = driver._parser().parse_args(["sweep", "--short", "/some/repo"])
    assert (parsed.short, parsed.repo) == (True, "/some/repo")


def test_a_sweep_writes_the_audits_it_starts_for_an_audit_that_waits(tmp_path):
    """performance waits on crap-audit's suite run only when the sweep starts
    crap-audit: `<run>/plan.json` names the audits started (#2012)."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    r = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "duplication,performance")
    plan = json.loads(Path(tmp, "out", sweep.PLAN_FILE).read_text())
    assert sorted(plan["spawned"]) == ["duplication", "performance"], (plan, r.stdout)


POLISH_REPOS = [
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
]


def _origin_repo(tmp_path, dirname, remote_name):
    """A repo at `dirname` tracking `app.js`, its origin `caneff/<remote_name>`."""
    (path,) = _mkdirs(tmp_path, dirname)
    _git_init_tracking(path, "app.js")
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "remote",
            "add",
            "origin",
            f"https://github.com/caneff/{remote_name}.git",
        ],
        check=True,
        env=procs.scrubbed_env(),
    )
    return path


def test_polish_audit_is_planned_on_a_named_repo_and_not_applicable_elsewhere(tmp_path):
    """#2082: a repo whose origin is one of `polish-audit`'s `repos` plans it;
    any other reports it not applicable with the repo's name, and a checkout
    with no origin is never planned on a guess, and says git could not read
    one rather than naming a cause nobody checked. The checkout's own
    directory name is not what matches (a sweep runs in a scratch worktree)."""
    (cache_dir,) = _mkdirs(tmp_path, "cache_dir")
    for name in POLISH_REPOS:
        repo = _origin_repo(tmp_path, f"wt-{name}", name)
        plan = sweep.plan_sweep(repo, ["polish-audit"], force=True, base=cache_dir)
        assert plan.to_run == ["polish-audit"] and plan.not_applicable == {}, name
    other = _origin_repo(tmp_path, "penpa-edit-copy", "agent-skills")
    plan = sweep.plan_sweep(other, ["polish-audit"], force=True, base=cache_dir)
    assert "agent-skills" in plan.not_applicable["polish-audit"], plan
    (bare,) = _mkdirs(tmp_path, "penpa-edit")
    _git_init_tracking(bare, "app.js")
    plan = sweep.plan_sweep(bare, ["polish-audit"], force=True, base=cache_dir)
    assert "could not read" in plan.not_applicable["polish-audit"], plan


def test_a_sweep_starts_polish_audit_on_a_named_repo_only(tmp_path):
    """#2082 through the driver and the fake `claude`: the named repo starts
    `/polish-audit`; the other gets a not-applicable manifest and no start."""
    (cache_dir, bin_dir) = _mkdirs(tmp_path, "cache_dir", "bin_dir")
    for dirname, remote, starts_polish in (
        ("named", "penpa-edit", True),
        ("other", "agent-skills", False),
    ):
        repo = _origin_repo(tmp_path, dirname, remote)
        starts = str(tmp_path / f"starts-{dirname}")
        Path(starts).write_text("")
        r = _sweep_with_fake_claude(
            repo, cache_dir, bin_dir, "polish-audit", FAKE_CLAUDE_STARTS=starts
        )
        assert ("/polish-audit" in Path(starts).read_text()) is starts_polish, r.stdout
        if not starts_polish:
            assert "[polish-audit] not applicable" in r.stdout, r.stdout
            manifest = json.loads(
                Path(
                    repo, "out", "manifests", "polish-audit", "manifest.json"
                ).read_text()
            )
            assert manifest["not_applicable"].startswith("repo agent-skills"), manifest


def test_a_default_sweep_never_invokes_an_opt_in_lens(tmp_path):
    """#2082: polish-audit is in the default sweep (not the short set), and its
    sweep prompt names the read-only lenses only, with no `driven` or `designer`
    (#2230) argument the skill would take as the opt-in."""
    from audits_data import SHORT_SET

    assert "polish-audit" in audits_data.AUDIT_NAMES and "polish-audit" not in SHORT_SET
    (cache_dir, bin_dir) = _mkdirs(tmp_path, "cache_dir", "bin_dir")
    repo = _origin_repo(tmp_path, "named", "penpa-edit")
    prompts = str(tmp_path / "prompts")
    Path(prompts).write_text("")
    _sweep_with_fake_claude(
        repo, cache_dir, bin_dir, "polish-audit", FAKE_CLAUDE_PROMPTS=prompts
    )
    prompt = Path(prompts).read_text()
    assert prompt.startswith(f"/polish-audit {repo}\n"), prompt
    assert (
        "The driven and designer lenses are opt-in by name and neither ever runs "
        "in a sweep: do not run them."
    ) in prompt, prompt


def test_the_repo_check_cli_answers_by_exit_code(tmp_path):
    """The skill's step 1: `auditlib.py --repo-applicable` exits 0 on a named
    repo, 3 on another, and 1 for an audit that lists no repos."""
    script = str(Path(Path(__file__).absolute().parent, "harness", "auditlib.py"))
    named = _origin_repo(tmp_path, "named", "penpa-edit")
    other = _origin_repo(tmp_path, "other", "agent-skills")

    def run(audit, repo):
        return subprocess.run(
            [sys.executable, script, "--repo-applicable", audit, repo],
            capture_output=True,
            text=True,
        )

    r = run("polish-audit", named)
    assert (r.returncode, r.stdout) == (0, "applicable\n"), r
    r = run("polish-audit", other)
    assert r.returncode == 3 and r.stdout.startswith(
        "not applicable: repo agent-skills"
    ), r
    r = run("dead-code", named)
    assert r.returncode == 1 and "dead-code lists no repos" in r.stderr, r
