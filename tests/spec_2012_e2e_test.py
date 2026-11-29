"""End-to-end test for spec #2012: three new audits and per-sweep numbers.

Each slice's public entry, driven the way a sweep reaches it:

- the set: `performance`, `orphan-files` and `dependencies` are in the audits
  data, `performance` is not in the short set, and the count all-audits'
  SKILL.md states is the length of the data (#2077, #2078, #2079);
- `orphan-files/audit.py --run` over its fixture repo prints exactly the
  answer key's rows (#2077);
- `dependencies/audit.py` parses each recorded tool output into the answer
  key's rows, and `--run` with no tool on PATH exits non-zero with no rows,
  never an empty list (#2078);
- `performance/audit.py --run` ranks a recorded durations file, refuses above
  the load limit with no rows, and `--time` on a shipping repo with no timing
  script prints the one "no timing script" finding (#2079, #2080);
- two driver sweeps of one repo through the fake `claude` and fake `gh`: the
  first index shows the sweep numbers with no change column, the second shows
  each change (#2081).

What a green run does NOT cover (the seam is blind to it):
- whether a model follows the three new SKILL.md files: each audit's judgment
  pass is prose a model reads, and only a real sweep exercises it;
- a real timed run: every timing here is a recorded file or the load limit,
  so whether a real hook or timing script is measured well is not seen;
- the rendered pages: the index and the reports are checked as HTML text,
  never opened in a browser.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "all-audits"))
sys.path.insert(0, str(ROOT / "all-audits" / "harness"))

import audits_data
import driver_test

NEW = ["performance", "orphan-files", "dependencies"]
NUMBER_WORDS = {16: "sixteen", 17: "seventeen", 18: "eighteen"}


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _run(args, cwd=ROOT, env=None):
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env or _env(),
        timeout=120,
    )


def _rows(stdout):
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def _key(rows, subject):
    return sorted((r["file"], r["category"], subject(r)) for r in rows)


def _orphan_subject(row):
    return row["extra"]["subject"]


def _dependency_subject(row):
    return row["summary"].split("'")[1]


def test_the_set_holds_the_three_new_audits_and_states_its_count():
    names = [a["name"] for a in audits_data.AUDITS]
    assert all(n in names for n in NEW), names
    assert "performance" not in audits_data.SHORT_SET
    skill = (ROOT / "all-audits" / "SKILL.md").read_text()
    word = NUMBER_WORDS[len(names)]
    assert f"## The set — {word} skills" in skill
    for name in NEW:
        assert (ROOT / name / "SKILL.md").is_file()
        assert (
            "disable-model-invocation: true" in (ROOT / name / "SKILL.md").read_text()
        )


def test_orphan_files_cli_matches_its_answer_key(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "orphan-files" / "fixtures" / "repo", repo)
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_env())
    subprocess.run(["git", "-C", str(repo), "add", "-A", "-f"], check=True, env=_env())
    r = _run(["orphan-files/audit.py", "--run", str(repo)])
    assert r.returncode == 0, r.stderr
    key = json.loads(
        (ROOT / "orphan-files" / "fixtures" / "answer-key.json").read_text()
    )
    assert _key(_rows(r.stdout), _orphan_subject) == sorted(
        map(tuple, key["mechanical"])
    )


def test_dependencies_cli_reads_recorded_output_and_fails_with_no_tools(tmp_path):
    fixtures = ROOT / "dependencies" / "fixtures"
    key = json.loads((fixtures / "answer-key.json").read_text())["mechanical"]
    for tool, rel in [
        ("deptry", "py/deptry-output.json"),
        ("pip-audit", "py/pip-audit-output.json"),
        ("knip", "js/knip-output.json"),
        ("npm-audit", "js/npm-audit.json"),
    ]:
        r = _run(["dependencies/audit.py", tool, str(fixtures / rel)])
        assert r.returncode == 0, (tool, r.stderr)
        assert _key(_rows(r.stdout), _dependency_subject) == sorted(
            map(tuple, key[tool])
        ), tool

    project = tmp_path / "py"
    shutil.copytree(fixtures / "py", project)
    env = {**_env(), "PATH": str(tmp_path / "empty-bin")}
    os.makedirs(env["PATH"])
    r = _run(["dependencies/audit.py", "--run", str(project)], env=env)
    assert r.returncode == 2 and r.stdout == "", (r.returncode, r.stdout)
    assert "deptry" in r.stderr


def test_performance_cli_ranks_a_recording_and_refuses_above_the_load(tmp_path):
    fixtures = ROOT / "performance" / "fixtures"
    recording = json.loads((fixtures / "durations.json").read_text())
    recording["measured_at"] = time.time()
    recording["load_1min"] = 0.5
    rec = tmp_path / "durations.json"
    rec.write_text(json.dumps(recording))
    repo = fixtures / "repo"

    r = _run(
        [
            "performance/audit.py",
            "--run",
            str(repo),
            "--durations",
            str(rec),
            "--max-load",
            "1000",
        ]
    )
    assert r.returncode == 0, r.stderr
    slow = [row for row in _rows(r.stdout) if row["category"].startswith("slow-")]
    assert slow, r.stdout
    seconds = [
        row["extra"]["seconds"] for row in slow if row["category"] == "slow-test"
    ]
    assert seconds == sorted(seconds, reverse=True), seconds

    recording["load_1min"] = 99.0
    rec.write_text(json.dumps(recording))
    r = _run(
        [
            "performance/audit.py",
            "--run",
            str(repo),
            "--durations",
            str(rec),
            "--max-load",
            "8",
        ]
    )
    assert r.returncode == 3 and r.stdout == "", (r.returncode, r.stdout)


def test_performance_time_on_a_shipping_repo_with_no_script_is_one_finding(tmp_path):
    repo = tmp_path / "penpa-edit"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_env())
    r = _run(["performance/audit.py", "--time", str(repo), "--max-load", "1000"])
    assert r.returncode == 0, r.stderr
    rows = _rows(r.stdout)
    assert len(rows) == 1 and "timing script" in rows[0]["summary"], rows


def test_two_sweeps_record_the_numbers_and_the_second_shows_each_change(tmp_path):
    tmp = str(tmp_path)
    (a,), env = driver_test._multi_fixture(tmp, ["alpha"])
    driver_test._push_file(a, "mod.py", "x = 1\n")
    first = Path(driver_test._numbers_sweep(a, env, tmp, "4"), "index.html").read_text()
    assert "Sweep numbers" in first
    assert "Change since the last sweep" not in first
    time.sleep(1.1)  # the sweep id is the second it started in
    driver_test._push_file(a, "more.py", "y = 2\nz = 3\n")
    collection = driver_test._numbers_sweep(a, env, tmp, "6")
    second = Path(collection, "index.html").read_text()
    assert "Change since the last sweep" in second
    assert re.search(
        r"<td>Tracked lines, Python</td><td>[^<]*</td><td>\+2</td>", second
    ), second
    assert re.search(r"<td>Clone percentage</td><td>[^<]*</td><td>\+2%</td>", second), (
        second
    )
    numbers = json.loads(Path(collection, "sweep-numbers.json").read_text())["numbers"]
    assert "missing" in numbers["seam_seconds"] or numbers["seam_seconds"].get(
        "missing"
    )
