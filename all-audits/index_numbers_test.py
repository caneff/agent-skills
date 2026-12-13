"""Tests for the sweep driver: index numbers."""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).absolute().parent.parent / "common"))
import fixture_identity
import procs
import sweep
from driver_testlib import (  # noqa: F401
    _bodies,
    _finding,
    _findings_file,
    _git_out,
    _index_repo,
    _load,
    _mkdirs,
    _multi,
    _multi_fixture,
    _record_env,
    _run_index,
    _sandboxed_home,
    _swept_with_record,
)

# --- sweep numbers (#2081) -----------------------------------------------------


def _push_file(repo, name, text):
    Path(repo, name).write_text(text)
    _git_out(repo, "add", ".")
    _git_out(repo, *fixture_identity.c_args(), "commit", "-q", "-m", f"add {name}")
    _git_out(repo, "push", "-q", "origin", "main")


def _numbers_sweep(a, env, tmp, clone, returncode=0):
    """One sweep of `a` with the fake duplication and crap-audit; returns
    its stored collection."""
    crap = _findings_file(
        tmp,
        [
            {
                "file": "m.py",
                "line": 1,
                "summary": "fn scores CRAP 31.0",
                "extra": {"crap": 31.0},
            }
        ],
        "crap.jsonl",
    )
    extra = {"SWEEP_NO_SEAM": "1", "FAKE_CLAUDE_FINDINGS_FILE": crap}
    if clone is not None:
        extra["FAKE_CLAUDE_CLONE_PERCENT"] = clone
    r = _multi(
        [a], env, "--only", "duplication,crap-audit", "--force", **extra
    )  # the first sweep filed a record, still open
    assert r.returncode == returncode, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", "alpha"))
    return str(
        Path(base, sorted(p.name for p in Path(base).iterdir())[-1], "collection")
    )


def test_two_sweeps_the_second_index_shows_each_change_and_the_first_shows_none(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _push_file(a, "mod.py", "x = 1\n")
    first = Path(_numbers_sweep(a, env, tmp, "4"), "index.html").read_text()
    assert "Sweep numbers" in first and "Tracked lines, Python" in first
    assert "Change since the last sweep" not in first
    time.sleep(1.1)  # the sweep id is the second it started in
    _push_file(a, "more.py", "y = 2\nz = 3\n")
    second = Path(_numbers_sweep(a, env, tmp, "6"), "index.html").read_text()
    assert "Change since the last sweep" in second
    row = lambda label: re.search(
        rf"<tr><td>{re.escape(label)}</td><td>[^<]*</td><td>([^<]*)</td>", second
    ).group(1)
    assert row("Tracked lines, Python") == "+2"
    assert row("Clone percentage") == "+2%"
    assert row("Ten worst CRAP scores") == "worst score no change"
    assert row("Full-seam seconds").startswith("not comparable")


def test_a_number_whose_audit_did_not_run_is_shown_missing_not_zero(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    collection = _numbers_sweep(
        a, env, tmp, None, returncode=1
    )  # duplication writes no manifest: a failed audit
    page = Path(collection, "index.html").read_text()
    assert re.search(
        r"<td>Clone percentage</td><td>missing: duplication did not run this sweep</td>",
        page,
    ), page
    assert "<td>Clone percentage</td><td>0" not in page
    assert json.loads(Path(collection, "sweep-numbers.json").read_text())["numbers"][
        "clone_percent"
    ]["missing"]


STORED_NUMBERS = {
    "numbers": {
        "lines": {"Python": 12345},
        "tests": 777,
        "seam_seconds": 9.5,
        "seam_load": 1.5,
        "clone_percent": 3.0,
        "worst_crap": [],
    },
    "previous": None,
}


def _store_numbers(collection):
    path = str(Path(collection, "sweep-numbers.json"))
    Path(path).write_text(json.dumps(STORED_NUMBERS))
    return path


def _shows_the_stored_numbers(page):
    return (
        "<td>Tests</td><td>777</td>" in page
        and "<td>Tracked lines, Python</td><td>12345</td>" in page
    )


def test_load_shows_the_stored_numbers_and_recomputes_none(tmp_path):
    """C11: `load` reads the stored sweep's `sweep-numbers.json`; a recompute
    would read the record's `owner/name`, no checkout, and show missing."""
    tmp = str(tmp_path)
    env = _swept_with_record(tmp)
    stored_dir = str(Path(tmp, "data", "all-audits", "alpha"))
    collection = str(
        Path(stored_dir, next(p.name for p in Path(stored_dir).iterdir()), "collection")
    )
    path = _store_numbers(collection)
    r = _load(env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    page = Path(collection, "index.html").read_text(encoding="utf-8")
    assert _shows_the_stored_numbers(page), page
    assert json.loads(Path(path).read_text()) == STORED_NUMBERS


def test_index_shows_the_stored_numbers_and_runs_no_seam(tmp_path):
    """C12: `index` over a fixture repo whose seam would leave a mark and
    whose files would count differently: the stored numbers are shown as
    they were, unchanged on disk, and the seam never runs."""
    out = str(tmp_path / "out")
    Path(out, "collection").mkdir(parents=True)
    path = _store_numbers(str(Path(out, "collection")))
    repo = _index_repo(out)
    Path(repo, "AGENTS.md").write_text(
        "## End-to-end seam\n\n- **Seam**: `touch seam-ran`\n"
    )
    Path(repo, "a_test.py").write_text("def test_a():\n    pass\n")
    subprocess.run(["git", "init", "-q", repo], check=True, env=procs.scrubbed_env())
    subprocess.run(
        ["git", "-C", repo, "add", "."], check=True, env=procs.scrubbed_env()
    )
    r = _run_index(out)
    assert r.returncode == 0, r.stdout + r.stderr
    page = Path(out, "collection", "index.html").read_text(encoding="utf-8")
    assert _shows_the_stored_numbers(page), page
    assert json.loads(Path(path).read_text()) == STORED_NUMBERS
    assert not Path(repo, "seam-ran").exists()


def test_an_only_sweep_never_times_the_seam(tmp_path):
    """S7: the full seam is timed only on a default sweep; `--only` shows it
    missing with that reason, and the declared seam never starts."""
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    mark = str(Path(tmp, "seam-ran"))
    _push_file(a, "AGENTS.md", f"## End-to-end seam\n\n- **Seam**: `touch {mark}`\n")
    r = _multi([a], env, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", "alpha"))
    collection = str(
        Path(base, sorted(p.name for p in Path(base).iterdir())[-1], "collection")
    )
    seam = json.loads(Path(collection, "sweep-numbers.json").read_text())["numbers"][
        "seam_seconds"
    ]
    assert isinstance(seam, dict) and "--only or --short" in seam["missing"], seam
    assert not Path(mark).exists()


def test_the_audit_record_carries_the_numbers_with_the_change(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _numbers_sweep(a, env, tmp, "4")
    time.sleep(1.1)
    _push_file(a, "more.py", "y = 2\n")
    rows = [_finding(1)]
    r = _multi(
        [a],
        env,
        "--only",
        "dead-code,duplication",
        "--force",
        **_record_env(tmp, rows, SWEEP_NO_SEAM="1", FAKE_CLAUDE_CLONE_PERCENT="4"),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    section = body.split("## Sweep numbers", 1)[1].split("\n## ", 1)[0]
    assert "| Number | This sweep | Change since the last sweep |" in section
    assert "| Tracked lines, Python | " in section and "| +1 |" in section
    assert "Clone percentage | 4% | no change |" in section


def test_ci_downloads_is_planned_only_for_a_repo_with_a_github_folder(tmp_path):
    """A repo with no `.github/` has no CI step to read, so ci-downloads is
    reported not applicable there, never run to a clean "nothing" (#2053)."""
    repo, cache_dir = _mkdirs(tmp_path, "repo", "cache_dir")
    subprocess.run(
        ["git", "-C", repo, "init", "-q"], check=True, env=procs.scrubbed_env()
    )
    plan = sweep.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.to_run == ["ci-downloads"]
    assert plan.not_applicable == {"ci-downloads": "no .github/"}

    Path(repo, ".github").mkdir()
    plan = sweep.plan_sweep(repo, ["ci-downloads"], force=False, base=cache_dir)
    assert plan.not_applicable == {}
