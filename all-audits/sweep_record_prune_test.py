"""Tests for the sweep driver: sweep record prune."""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import stored_sweeps
from driver_testlib import _multi, _multi_fixture, _sandboxed_home, _single, _stored  # noqa: F401


def test_closed_record_sweep_is_deleted_open_and_unreadable_are_kept_on_a_multi_sweep(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    closed, opened, broken = (
        _stored(tmp, "beta", "20200101-000000", 1),
        _stored(tmp, "beta", "20200102-000000", 2),
        _stored(tmp, "gamma", "20200103-000000", 3),
    )
    r = _multi([a], env, FAKE_GH_ISSUE_STATES="1=CLOSED,2=OPEN,3=FAIL")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(closed).exists()
    assert Path(opened).is_dir() and Path(broken).is_dir()
    assert (
        "#3" in r.stdout + r.stderr
        and "fake gh: issue view 3 failed" in r.stdout + r.stderr
    )


def test_closed_record_sweep_is_deleted_at_the_start_of_a_single_repo_sweep(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    closed, opened = (
        _stored(tmp, "beta", "20200101-000000", 1),
        _stored(tmp, "beta", "20200102-000000", 2),
    )
    r = _single(a, env, FAKE_GH_ISSUE_STATES="1=CLOSED,2=OPEN")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(closed).exists() and Path(opened).is_dir()


def test_unanswerable_state_keeps_the_stored_sweep(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    d = _stored(tmp, "beta", "20200101-000000", 1)
    _single(a, env, FAKE_GH_ISSUE_STATE="BOGUS")
    assert Path(d).is_dir()


# --- a stored sweep outlives its record until its specs close (#1851) -----------


def _prune_with_specs(tmp, monkeypatch, record_state, open_issues=None, **extra):
    """Set up one stored sweep (record #1 of `beta`, in `record_state`) and the
    fake `gh` environment, `issue list` answering `open_issues`. Returns the
    sweep dir; the caller runs `prune_closed_sweeps`."""
    (_a,), env = _multi_fixture(tmp, ["alpha"])
    d = _stored(tmp, "beta", "20200101-000000", 1)
    for k, v in {**env, "FAKE_GH_ISSUE_STATES": f"1={record_state}", **extra}.items():
        monkeypatch.setenv(k, v)
    if open_issues is not None:
        monkeypatch.setenv("FAKE_GH_OPEN_ISSUES", json.dumps(open_issues))
    return d


def _gh_log_text(tmp):
    path = str(Path(tmp, "gh.log"))
    return Path(path).read_text() if Path(path).exists() else ""


def _spec(number, sweep_dir, line="Sweep run: {}/collection"):
    return {"number": number, "body": "## Spec\n\n" + line.format(sweep_dir) + "\n"}


SWEEP = "/x/all-audits/beta/20200101-000000"


@pytest.mark.parametrize("spec_open, kept", [(True, True), (False, False)])
def test_a_closed_record_keeps_its_sweep_exactly_while_a_spec_filed_from_it_is_open(
    tmp_path, monkeypatch, capsys, spec_open, kept
):
    """The same closed record: its linked spec listed open keeps the sweep,
    absent from the open listing (closed) deletes it."""
    tmp = str(tmp_path)
    d = _prune_with_specs(
        tmp, monkeypatch, "CLOSED", [_spec(77, SWEEP)] if spec_open else []
    )
    stored_sweeps.prune_closed_sweeps(3)
    assert Path(d).is_dir() == kept
    assert ("#77" in capsys.readouterr().err) == kept
    # the lookup lists the record's own repo, not the current directory's
    assert "issue list --repo caneff/beta" in _gh_log_text(tmp)


@pytest.mark.parametrize(
    "line",
    [
        "Sweep run: {}/collection",
        "**Sweep run:** {}/collection",
        "- Sweep run: {}",
        "> Sweep run: {}/",
    ],
)
def test_a_spec_line_in_any_markdown_dress_keeps_the_sweep(tmp_path, monkeypatch, line):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", [_spec(77, SWEEP, line)])
    stored_sweeps.prune_closed_sweeps(3)
    assert Path(d).is_dir()


def test_a_closed_record_deletes_its_sweep_when_no_open_spec_names_it(
    tmp_path, monkeypatch
):
    tmp = str(tmp_path)
    # open issues that do not name this sweep: another sweep id, a longer id,
    # another repo, a mention outside a `Sweep run:` line, and one mid-line
    d = _prune_with_specs(
        tmp,
        monkeypatch,
        "CLOSED",
        [
            _spec(78, "/x/all-audits/beta/20200102-000000"),
            _spec(79, "/x/all-audits/beta/20200101-0000009"),
            _spec(80, "/x/all-audits/gamma/20200101-000000"),
            {"number": 81, "body": "see beta/20200101-000000 for context"},
            {"number": 82, "body": f"also note Sweep run: {SWEEP}/collection"},
        ],
    )
    stored_sweeps.prune_closed_sweeps(3)
    assert not Path(d).exists()


def test_a_failed_spec_lookup_keeps_the_sweep_and_says_so(
    tmp_path, monkeypatch, capsys
):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", FAKE_GH_ISSUE_LIST_EXIT="1")
    stored_sweeps.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "fake gh: issue list failed" in capsys.readouterr().err


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        '{"a": 1}',
        '[{"number": 1}]',
        json.dumps([{"number": i, "body": ""} for i in range(1000)]),
    ],
)
def test_an_unreadable_or_full_spec_listing_keeps_the_sweep(
    tmp_path, monkeypatch, capsys, reply
):
    """A reply that is not a list of bodies, or fills the `--limit` and so may
    hide an open spec, is not 'none open'."""
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "CLOSED", FAKE_GH_OPEN_ISSUES=reply)
    stored_sweeps.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "kept" in capsys.readouterr().err


def test_an_open_record_does_not_look_up_specs(tmp_path, monkeypatch):
    tmp = str(tmp_path)
    d = _prune_with_specs(tmp, monkeypatch, "OPEN", FAKE_GH_ISSUE_LIST_EXIT="1")
    stored_sweeps.prune_closed_sweeps(3)
    assert Path(d).is_dir()
    assert "issue view 1" in _gh_log_text(tmp) and "issue list" not in _gh_log_text(tmp)


def test_single_repo_run_folders_past_three_days_are_still_pruned(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    old = str(Path(tmp, "cache", "all-audits", "run-20200101-000000"))
    Path(old).mkdir(parents=True)
    os.utime(old, (0, 0))
    r = _single(a, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not Path(old).exists()
