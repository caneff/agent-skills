"""The second opinion through `multi`, the stored sweep and the audit record
(#2482): `driver.py multi --second-opinion`, then `load` and `index`, as
subprocesses with the fake `claude`, `agy` and `gh`."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import audit_record
from agy_half_test import _home, _lines
from audit_record_test import _model
from driver_testlib import (
    _bodies,
    _findings_file,
    _gh_calls,
    _load,
    _multi,
    _multi_fixture,
    _multi_page_dirs,
    _page_rows,
    _run_index,
)

HERE = Path(__file__).absolute().parent
URL = "https://github.com/caneff/alpha/issues/42"


def _row(file="a.py", line=10):
    return {
        "file": file,
        "line": line,
        "category": "c",
        "bucket": "cut",
        "summary": f"agy saw {file}",
    }


def _swept(tmp_path, claude_rows, agy_rows, flag=True, **extra):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(tmp, "bin", "agy").symlink_to(HERE / "fake_agy_fixture.sh")
    env = {
        **env,
        "HOME": _home(tmp_path),
        "FAKE_GH_BODIES": str(Path(tmp, "bodies.log")),
        "FAKE_GH_ISSUE_URL": URL,
        "FAKE_AGY_STARTS": str(Path(tmp, "agy-starts")),
        "FAKE_CLAUDE_FINDINGS_FILE": _findings_file(tmp, claude_rows, "cf.jsonl"),
        "FAKE_AGY_FINDINGS_FILE": _findings_file(tmp, agy_rows, "af.jsonl"),
        **extra,
    }
    r = _multi([a], env, *(("--second-opinion",) if flag else ()))
    assert r.returncode == 0, r.stdout + r.stderr
    return env


def _stored_index(tmp_path):
    sweeps = Path(tmp_path, "data", "all-audits", "alpha")
    return next(sweeps.iterdir()) / "collection" / "index.html"


def _body(index):
    """The page without its title, which names the checkout it was built for."""
    return re.sub(r"<h1>.*?</h1>", "", index.read_text())


def test_multi_starts_one_agy_audit_per_audit_and_without_the_flag_none(tmp_path):
    on, off = tmp_path / "on", tmp_path / "off"
    on.mkdir(), off.mkdir()
    env = _swept(on, [], [])
    assert len(_lines(env["FAKE_AGY_STARTS"])) == 1
    assert Path(_stored_index(on).parent, "agy", "dead-code", "report.html").is_file()
    env = _swept(off, [], [], flag=False)
    assert _lines(env["FAKE_AGY_STARTS"]) == []
    assert not Path(_stored_index(off).parent, "agy").exists()


def test_load_and_index_show_the_stored_second_opinion_and_start_nothing(tmp_path):
    env = _swept(
        tmp_path, [_row("shared.py"), _row("c.py")], [_row("shared.py"), _row("g.py")]
    )
    index = _stored_index(tmp_path)
    first = _body(index)
    assert 'href="agy/dead-code/report.html"' in first and "agy only (1)" in first
    claude_starts = _lines(env["FAKE_CLAUDE_STARTS"])
    index.unlink()
    r = _load(env, "42")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _body(index) == first
    index.unlink()
    shown = _run_index(str(index.parent.parent))
    assert shown.returncode == 0, shown.stdout + shown.stderr
    assert _body(index) == first
    assert _lines(env["FAKE_AGY_STARTS"]) == _lines(env["FAKE_AGY_STARTS"])[:1]
    assert _lines(env["FAKE_CLAUDE_STARTS"]) == claude_starts


def test_the_multi_repo_page_links_each_repos_agy_reports(tmp_path):
    _swept(tmp_path, [_row()], [_row()])
    (page_dir,) = _multi_page_dirs(str(tmp_path))
    _, row = _page_rows(Path(page_dir, "index.html").read_text())["alpha"]
    assert re.search(r'<a href="[^"]*agy/dead-code/report\.html">agy</a>', row), row


def test_the_record_names_agy_status_and_agy_only_count_and_files_for_agy_alone(
    tmp_path,
):
    env = _swept(tmp_path, [], [_row("g.py"), _row("h.py", 50)])
    assert len(_gh_calls(env, "issue create")) == 1
    body = _bodies(env)
    assert "## Second opinion (agy)" in body
    assert "- dead-code: done, agy-only findings: 2" in body
    assert "## Failed audits" not in body


def test_an_agy_failure_is_in_the_record_but_not_its_failed_list(tmp_path):
    env = _swept(tmp_path, [_row()], [], FAKE_AGY_EXIT="3")
    body = _bodies(env)
    assert re.search(
        r"- dead-code: failed: .*exited 3.*agy-only findings: not compared", body
    )
    assert "## Failed audits" not in body


def test_a_sweep_with_nothing_from_either_model_files_no_record(tmp_path):
    env = _swept(tmp_path, [], [])
    assert _gh_calls(env, "issue create") == []


def test_a_bad_agy_pool_size_stops_multi_before_any_repo_is_touched(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    env = {**env, "HOME": _home(tmp_path), "SWEEP_AGY_JOBS": "0"}
    r = _multi([a], env, "--second-opinion")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "SWEEP_AGY_JOBS must be a positive integer" in r.stderr
    assert "multi-repo index" not in r.stdout
    assert not Path(tmp, "data", "all-audits").exists()


def test_worth_filing_counts_agy_only_findings():
    assert audit_record.worth_filing(_model(agy={"x": "done"}, agy_only={"x": 1}))
    assert not audit_record.worth_filing(_model(agy={"x": "done"}, agy_only={"x": 0}))
    assert not audit_record.worth_filing(_model())
