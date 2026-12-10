"""The Gemini usage preflight: `gemini-usage-gate.py` reads the cached
`agy -p /usage` reading and answers with an exit status a controller can branch
on — 0 proceed, 20 capped (skip, no run), 30 no reading (skip, no run), 40 under
the size threshold.

Every run gets `HOME` set to its temporary directory, so neither the real
kill-switch file nor the real cache reaches a test.

Seam: the script's command line — stdout line and exit status — against a cache
file under a temporary `HOME`, with a stub `agy` the first thing on `PATH`.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gemini_usage_fixtures import (
    CACHE_REL,
    DAY,
    EPOCH_ZERO,
    SWITCH_REL,
    bucket,
    buckets,
    cache,
    install_agy,
    reply,
    stamp,
    write_agy_token,
)

GATE = str(HERE / "gemini-usage-gate.py")
GIT = shutil.which("git")

FAKE_GH = """#!{py}
import json, os, sys
# gh issue view <n> --json labels
n = sys.argv[3]
names = json.loads(os.environ.get("FAKE_LABELS", "{{}}")).get(n, [])
print(json.dumps({{"labels": [{{"name": x}} for x in names]}}))
"""


@pytest.fixture
def newdir(tmp_path_factory):
    return lambda: tmp_path_factory.mktemp("d")


def put_cache(home, content):
    path = Path(home) / CACHE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def run(newdir, cache, *args):
    """(exit status, stdout) with `cache` (a dict, a str, or None) as the cache file and a stub
    `agy`, the only thing on `PATH`, that fails."""
    d = newdir()
    if cache is not None:
        put_cache(d, cache)
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir)}
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    return p.returncode, p.stdout


def run_live(newdir, stale_cache, live, *args, switch=False):
    """A stale cache with a stub `agy` answering `live` (a reply, a str, or None: it fails).

    Returns (exit status, stdout, the cache file's content after the run)."""
    d = newdir()
    path = put_cache(d, stale_cache)
    if switch:
        (d / SWITCH_REL).parent.mkdir(parents=True)
        (d / SWITCH_REL).touch()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir)}
    if live is not None:
        env["FAKE_AGY"] = live if isinstance(live, str) else json.dumps(live)
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    assert (d / "agy-called").exists(), f"the live read missed the stub: {p.stdout!r}"
    return p.returncode, p.stdout, json.loads(path.read_text())


def assert_gate(got, want_status, want_text=None):
    status, out = got
    assert status == want_status, f"exit {status}, want {want_status}: {out!r}"
    if want_text:
        assert want_text in out, f"{want_text!r} not in {out!r}"


def test_headroom(newdir):
    assert_gate(run(newdir, cache(44)), 0, "44%")


# The reserve ceiling: a launch stops at 70%, so the weekly audit keeps the rest.
def test_one_below_the_ceiling(newdir):
    assert_gate(run(newdir, cache(69)), 0, "69%")


def test_at_the_ceiling_names_the_percent_and_reset(newdir):
    resets = time.time() + 2 * DAY
    status, out = run(newdir, cache(70, resets=resets))
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(resets))
    assert (status, out) == (
        20,
        f"usage 70% at or above reserve ceiling 70%, resets {when}\n",
    ), (status, out)


def test_above_the_ceiling(newdir):
    assert_gate(run(newdir, cache(95)), 20, "reserve ceiling 70%")


# `--audit` lifts the ceiling to the 100% cap: the audit may spend the reserve.
def test_audit_above_the_ceiling(newdir):
    assert_gate(run(newdir, cache(95), "--audit"), 0, "95%")


def test_audit_at_the_cap(newdir):
    assert_gate(run(newdir, cache(100), "--audit"), 20, "capped")


def test_capped(newdir):
    status, out = run(newdir, cache(100, resets=time.time() + 5 * DAY))
    assert_gate((status, out), 20, "100%")
    # A PR gated at the cap answers the ceiling line, never a line of its own: the audit reads only
    # `ceiling` skip rows, so a cap-worded line would leave that PR out of
    # the audit for good.
    assert "reserve ceiling 70%" in out and "capped" not in out, out
    assert (
        "resets" in out
        and time.strftime("%Y-%m-%d", time.localtime(time.time() + 5 * DAY)) in out
    ), out


def stale():
    return cache(5, fetched=time.time() - 3600)


# The percent is `1 - remaining_fraction` of `gemini-weekly`; the 5-hour bucket does not move it.
def test_weekly_governs_not_the_five_hour_bucket(newdir):
    assert_gate(run(newdir, cache(10, five_hour=100)), 0, "10%")


# The gate reads `gemini-weekly` alone: a 5-hour bucket with no reading (an idle window reads
# 1970) neither stops the gate nor sends it to `agy`.
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: cache(items=buckets()[:1]), id="no five-hour bucket"),
        pytest.param(
            lambda: broken(1, remaining_fraction=None), id="no five-hour fraction"
        ),
        pytest.param(
            lambda: broken(1, reset_time=EPOCH_ZERO), id="1970 five-hour reset"
        ),
    ],
)
def test_a_five_hour_bucket_with_no_reading_still_proceeds(newdir, make):
    d = newdir()
    put_cache(d, make())
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    p = subprocess.run(
        [sys.executable, GATE],
        env={"HOME": str(d), "PATH": str(bindir)},
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stdout
    assert not (d / "agy-called").exists(), "a fresh weekly reading needs no refresh"


# Q15 (spec #2241): `agy` reports a week nothing has drawn on as a fraction of exactly 1 with a
# 1970 reset. That pair is 0% used, not "no reading"; a 1970 reset beside any other fraction stays
# unknown (`test_absent_or_malformed_cache_is_unknown`, "1970 reset", at 5% used).
def unused_week():
    return [bucket("gemini-weekly", 0, EPOCH_ZERO), bucket("gemini-5h", 0, EPOCH_ZERO)]


def test_an_unused_week_in_the_cache_proceeds_at_zero(newdir):
    assert_gate(
        run(newdir, cache(items=unused_week())),
        0,
        "gemini usage 0% — ok, resets on first use",
    )


def test_an_unused_week_read_live_proceeds_and_is_cached(newdir):
    status, out, after = run_live(newdir, stale(), reply(unused_week()))
    assert_gate((status, out), 0, "gemini usage 0% — ok, resets on first use")
    assert after["buckets"]["gemini-weekly"]["reset_time"] == EPOCH_ZERO, after


def test_percent_of_an_unused_week_is_zero_at_epoch_zero(newdir):
    status, out, _ = run_live(newdir, cache(10), reply(unused_week()), "--percent")
    assert (status, out) == (0, "0 0\n"), out


@pytest.mark.parametrize("pct", [1, 50, 100], ids=["99% left", "50% left", "none left"])
def test_a_1970_reset_beside_any_other_fraction_is_unknown(newdir, pct):
    items = [bucket("gemini-weekly", pct, EPOCH_ZERO), bucket("gemini-5h", 0)]
    assert_gate(run(newdir, cache(items=items)), 30, "gemini usage unknown")


def test_a_fraction_that_does_not_divide_evenly(newdir):
    # 1 - 0.3 is 0.7, which times 100 is 70.00000000000001 in floating point.
    items = buckets()
    items[0]["remaining_fraction"] = 0.3
    assert_gate(run(newdir, cache(items=items)), 20, "usage 70% at or above")


def broken(index, **changes):
    """A fresh cache whose bucket `index` (0 weekly, 1 five-hour) has `changes`; None drops the key."""
    items = buckets()
    for key, value in changes.items():
        if value is None:
            del items[index][key]
        else:
            items[index][key] = value
    return cache(items=items)


# Absent or malformed is never headroom.
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: None, id="no cache"),
        pytest.param(stale, id="stale cache"),
        pytest.param(lambda: "not json", id="corrupt cache"),
        pytest.param(lambda: "[]", id="list cache"),
        pytest.param(lambda: "5", id="scalar cache"),
        pytest.param(lambda: {"fetchedAt": time.time()}, id="no buckets"),
        pytest.param(lambda: cache(items=buckets()[1:]), id="no weekly bucket"),
        pytest.param(
            lambda: broken(0, remaining_fraction=None), id="no weekly fraction"
        ),
        pytest.param(lambda: broken(0, remaining_fraction="1"), id="string fraction"),
        pytest.param(lambda: broken(0, remaining_fraction=True), id="bool fraction"),
        pytest.param(
            lambda: broken(0, remaining_fraction=float("nan")), id="NaN fraction"
        ),
        pytest.param(lambda: broken(0, remaining_fraction=1.5), id="fraction over 1"),
        pytest.param(
            lambda: broken(0, remaining_fraction=-0.1), id="negative fraction"
        ),
        pytest.param(lambda: broken(0, reset_time=None), id="no reset time"),
        pytest.param(lambda: broken(0, reset_time=EPOCH_ZERO), id="1970 reset"),
        pytest.param(lambda: broken(0, reset_time="soon"), id="unparsable reset"),
        pytest.param(
            lambda: broken(0, reset_time="2999-01-01T00:00:00"), id="reset with no zone"
        ),
        pytest.param(
            lambda: cache(100, resets=time.time() - 60), id="rolled-over window"
        ),
        pytest.param(
            lambda: json.dumps(cache()).replace(
                '"fetchedAt": ', '"fetchedAt": NaN, "x": '
            ),
            id="NaN fetch time",
        ),
    ],
)
def test_absent_or_malformed_cache_is_unknown(newdir, make):
    assert_gate(run(newdir, make()), 30, "gemini usage unknown")


# A stale cache is refreshed from `agy`, and the refreshed reading — not the stale one — decides.
# The stale cache says 5%; `agy` says 100%.
def test_refresh_reads_live(newdir):
    status, out, after = run_live(newdir, stale(), reply(buckets(100)))
    assert_gate((status, out), 20, "100%")
    assert "reserve ceiling 70%" in out, out
    assert after["buckets"]["gemini-weekly"]["remaining_fraction"] == 0, after
    assert time.time() - after["fetchedAt"] < 60, f"fetchedAt not renewed: {after}"


def test_the_live_read_starts_agy_without_herdr_variables(newdir):
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir), "HERDR_PANE_ID": "w1:p1"}
    env["FAKE_AGY"] = json.dumps(reply(buckets(5)))
    subprocess.run([sys.executable, GATE, "--percent"], env=env, capture_output=True)
    assert json.loads((d / "agy-herdr").read_text()) == []


@pytest.mark.parametrize(
    "live",
    [
        pytest.param(None, id="agy fails"),
        pytest.param("not json", id="agy prints no JSON"),
        pytest.param({"status": "ERROR", "error": "quota reached"}, id="error reply"),
        pytest.param(
            dict(reply(buckets(5)), status="ERROR"), id="error status beside a reading"
        ),
        pytest.param(reply([]), id="empty group"),
        pytest.param(
            reply([bucket("gemini-weekly", 5, EPOCH_ZERO), bucket("gemini-5h", 0)]),
            id="1970 reset",
        ),
    ],
)
def test_a_refresh_with_no_reading_is_unknown_and_leaves_the_cache(newdir, live):
    before = stale()
    status, out, after = run_live(newdir, before, live)
    assert_gate((status, out), 30)
    assert after == before, f"a failed refresh must leave the cache alone: {after}"


def test_a_fresh_cache_never_calls_agy(newdir):
    d = newdir()
    put_cache(d, cache(5))
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    p = subprocess.run(
        [sys.executable, GATE],
        env={"HOME": str(d), "PATH": str(bindir)},
        capture_output=True,
        text=True,
    )
    assert (p.returncode, (d / "agy-called").exists()) == (0, False), p.stdout


# `--percent` prints the weekly percentage and reset time from a live read, never the cache: a
# cached 10% must not stand in for the 12% the pass just spent.
def test_percent_reads_live_not_the_cache(newdir):
    reset = int(time.time() + 4 * DAY)
    items = buckets(resets=stamp(reset))
    items[0]["remaining_fraction"] = 0.875
    status, out, _ = run_live(newdir, cache(10), reply(items), "--percent")
    assert (status, out) == (0, f"12.5 {reset}\n"), (status, out)


# A fresh-looking cache with no live answer is unknown, never the cached number.
def test_percent_fresh_cache_without_live_answer_is_unknown(newdir):
    status, out, _ = run_live(newdir, cache(10), None, "--percent")
    assert (status, out) == (30, "unknown\n"), (status, out)


def test_percent_rolled_over_live_window_is_unknown(newdir):
    live = reply(buckets(5, resets=time.time() - 60))
    assert run_live(newdir, cache(10), live, "--percent")[:2] == (30, "unknown\n")


def test_percent_with_no_cache_and_a_failing_agy_is_unknown(newdir):
    assert run(newdir, None, "--percent") == (30, "unknown\n")


# An unreadable reading keeps stdout's `unknown` and says why on stderr.
def test_percent_names_the_cause_on_stderr_and_keeps_stdout(newdir):
    d = newdir()
    # A copy of the gate with no helper beside it: the helper load raises FileNotFoundError.
    (d / "implement").mkdir()
    gate = d / "implement" / "gemini-usage-gate.py"
    gate.write_text(Path(GATE).read_text())
    p = subprocess.run(
        [sys.executable, str(gate), "--percent"],
        env={"HOME": str(d), "PATH": "/nonexistent"},
        capture_output=True,
        text=True,
    )
    assert (p.returncode, p.stdout) == (30, "unknown\n"), (
        p.returncode,
        p.stdout,
        p.stderr,
    )
    assert "gemini usage unknown: FileNotFoundError:" in p.stderr, p.stderr


# The kill switch: `~/.config/agent-skills/gemini-reviews-off`, any content,
# turns the gate to CAPPED before any cache read or `agy` call.


def run_switch(newdir, content, *args):
    """(exit status, stdout, switch path) with the switch file under a temporary HOME holding
    `content` (None: no file), and a headroom cache that would proceed if it were read."""
    d = newdir()
    path = d / SWITCH_REL
    if content is not None:
        path.parent.mkdir(parents=True)
        path.write_text(content)
    put_cache(d, cache(5))
    env = {"HOME": str(d), "PATH": "/nonexistent"}
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    return p.returncode, p.stdout, str(path)


@pytest.mark.parametrize("content", ["", "off\n"], ids=["empty", "any content"])
def test_switch_present_is_capped(newdir, content):
    status, out, path = run_switch(newdir, content)
    want = f"gemini reviews off by Chris's ruling ({path}) — remove the file to re-enable\n"
    assert (status, out) == (20, want), f"switch {content!r}: {(status, out)!r}"


def test_switch_absent(newdir):
    status, out, _ = run_switch(newdir, None)
    assert_gate((status, out), 0, "5%")


# The audit's launch is still a launch: the switch wins over `--audit` too.
def test_switch_beats_audit(newdir):
    assert_gate(run_switch(newdir, "", "--audit")[:2], 20, "gemini reviews off")


# `--percent` is a reading, not a launch: the switch leaves it alone.
# A number in the output proves the switch was ignored: honouring it would print no number.
def test_switch_leaves_percent_alone(newdir):
    reset = int(time.time() + 4 * DAY)
    live = reply(buckets(12, resets=stamp(reset)))
    status, out, _ = run_live(newdir, cache(10), live, "--percent", switch=True)
    assert (status, out) == (0, f"12 {reset}\n"), (status, out)


# With the switch present the gate reads no usage: a disabled gate costs no RPC. A stale cache would
# make any read run `agy`, which leaves `<HOME>/agy-called` behind.
def test_switch_reads_no_usage(newdir):
    cwd, env = fake_repo(newdir, {"a.py": 5}, switch=True, stale=True)
    p = subprocess.run(
        [sys.executable, GATE, "--base", "main", "--tickets", "1"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    assert "gemini reviews off" in p.stdout and p.returncode == 20, (
        p.returncode,
        p.stdout,
    )
    assert not (Path(env["HOME"]) / "agy-called").exists(), (
        "the switch still read usage"
    )


# The size check: `--base <ref> --tickets <n>...` makes the gate measure
# the PR branch's churn against <ref> (added plus deleted lines outside
# tests and Markdown) and answer 40 when it is under SIZE_THRESHOLD, before
# any usage read. A `needs-gemini` label on any ticket bypasses it.


def write_lines(root, rel, count):
    """`count` lines at `rel`, or `count` itself when it is bytes (a binary file)."""
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(
            count
            if isinstance(count, bytes)
            else "".join(f"line {i}\n" for i in range(count)).encode()
        )


def fake_repo(
    newdir,
    changes,
    base_files=None,
    moves=(),
    labels=None,
    pct=5,
    switch=False,
    stale=False,
):
    """Returns (repo, env): a fabricated repo whose `main` holds `seed.py` and `base_files`
    ({path: line count}), and whose checked-out `pr` branch renames each (src, dst) of `moves`
    and writes `changes` on top. `labels` maps a ticket number to its label names, served by a
    fake `gh`; `env` runs the gate there with a `pct` usage cache and, with `switch`, the kill
    switch. With `stale` the cache is an hour old, so any usage read runs the fake `agy`, which
    leaves `<HOME>/agy-called` behind."""
    d = str(newdir())
    repo = str(Path(d) / "repo")
    Path(repo).mkdir()
    bindir = str(Path(d) / "bin")
    Path(bindir).mkdir()
    (Path(bindir) / "git").symlink_to(GIT)
    with (Path(bindir) / "gh").open("w") as f:
        f.write(FAKE_GH.format(py=sys.executable))
    (Path(bindir) / "gh").chmod(0o755)
    install_agy(bindir)
    write_agy_token(d)
    genv = {"HOME": d, "PATH": bindir, **fixture_identity.env()}

    def g(*a):
        return subprocess.run(
            [GIT, *a], cwd=repo, env=genv, check=True, capture_output=True
        )

    g("init", "-q", "-b", "main")
    for rel, count in dict({"seed.py": 3}, **(base_files or {})).items():
        write_lines(repo, rel, count)
    g("add", "-A")
    g("commit", "-qm", "base")
    g("checkout", "-qb", "pr")
    for src, dst in moves:
        g("mv", src, dst)
    for rel, count in changes.items():
        write_lines(repo, rel, count)
    g("add", "-A")
    g("commit", "-q", "--allow-empty", "-m", "pr")
    put_cache(d, cache(pct, fetched=time.time() - 3600 if stale else None))
    if switch:
        (Path(d) / ".config" / "agent-skills").mkdir(parents=True)
        (Path(d) / SWITCH_REL).open("w").close()
    return repo, dict(genv, FAKE_LABELS=json.dumps(labels or {}))


def run_size(newdir, changes, tickets=("1",), base="main", **repo):
    """(exit status, stdout) of the gate run with `--base` and `--tickets` in a `fake_repo`."""
    cwd, env = fake_repo(newdir, changes, **repo)
    p = subprocess.run(
        [sys.executable, GATE, "--base", base, "--tickets", *tickets],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    return p.returncode, p.stdout


def test_size_at_threshold(newdir):
    assert_gate(run_size(newdir, {"a.py": 300}), 0, "5%")


# A proceed says why it proceeded: the churn that passed the threshold, or
# the label that forced a small PR on, with the churn it overrode.
def test_proceed_names_churn(newdir):
    assert_gate(run_size(newdir, {"a.py": 300}), 0, "churn 300 >= 300")


def test_proceed_names_label(newdir):
    assert_gate(
        run_size(newdir, {"a.py": 5}, labels={"1": ["needs-gemini"]}),
        0,
        "needs-gemini label forced it, churn 5 < 300",
    )


def test_no_size_check_no_churn_in_the_line(newdir):
    assert "churn" not in run(newdir, cache(5))[1], (
        "no size check, no churn in the line"
    )


def test_size_just_under_threshold(newdir):
    assert run_size(newdir, {"a.py": 299}) == (40, "under size threshold (299 < 300)\n")


def test_size_far_above(newdir):
    assert_gate(run_size(newdir, {"a.py": 5000}), 0, "5%")


# Tests and Markdown carry no churn: 2000 lines of them plus 10 counted lines is 10.
TESTS_MD = {
    "README.md": 400,
    "docs/x.md": 400,
    "a_test.py": 400,
    "b.test.sh": 400,
    "tool/audit.py": 200,
    "tests/helper.py": 100,
    "pkg/tests/fixture.json": 100,
}


def test_tests_and_markdown_carry_no_churn(newdir):
    assert run_size(newdir, TESTS_MD) == (40, "under size threshold (0 < 300)\n")


def test_tests_and_markdown_beside_counted_lines(newdir):
    assert run_size(newdir, dict(TESTS_MD, **{"x.sh": 10})) == (
        40,
        "under size threshold (10 < 300)\n",
    )


# Deleted lines count beside added ones: the PR's 3 seed lines removed and 297 added is 300.
def test_deletions_count(newdir):
    assert_gate(run_size(newdir, {"seed.py": 0, "b.py": 297}), 0, "5%")


# The forcing label, on any ticket of the clump, sends a small PR on to the usage read.
def test_label_forces(newdir):
    assert_gate(
        run_size(
            newdir, {"a.py": 5}, tickets=("7", "8"), labels={"8": ["needs-gemini"]}
        ),
        0,
        "5%",
    )


def test_ceiling_beats_label(newdir):
    assert_gate(
        run_size(newdir, {"a.py": 5}, labels={"1": ["needs-gemini"]}, pct=70),
        20,
        "usage 70% at or above reserve ceiling 70%",
    )


def test_ceiling_beats_a_large_pr(newdir):
    assert_gate(run_size(newdir, {"a.py": 5000}, pct=70), 20, "reserve ceiling 70%")


def test_other_labels_do_not_force(newdir):
    assert (
        run_size(newdir, {"a.py": 5}, labels={"1": ["ready-for-agent", "gemini"]})[0]
        == 40
    )


def test_switch_beats_label(newdir):
    assert_gate(
        run_size(newdir, {"a.py": 5}, labels={"1": ["needs-gemini"]}, switch=True),
        20,
        "gemini reviews off",
    )


def test_switch_beats_a_large_pr(newdir):
    assert_gate(run_size(newdir, {"a.py": 5000}, switch=True), 20, "gemini reviews off")


def test_switch_beats_a_small_pr(newdir):
    assert_gate(run_size(newdir, {"a.py": 5}, switch=True), 20, "gemini reviews off")


# A binary file has no lines to review: it counts 0 and does not break the count.
def test_binary_file_counts_zero(newdir):
    assert run_size(newdir, {"img.png": b"\x00\x89PNG" * 100, "a.py": 5}) == (
        40,
        "under size threshold (5 < 300)\n",
    )


# Every suite `tests/all.sh` discovers in this repo is a test file the size check skips, so the
# gate's patterns cannot drift from the discovery rules unnoticed. Cargo manifests are not tests.
def test_every_discovered_suite_is_skipped_by_the_size_check(newdir):
    suites = subprocess.run(
        ["bash", str(HERE.parent / "tests" / "all.sh"), "--list"],
        cwd=HERE,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    suites = [x for x in suites if x and not x.endswith("Cargo.toml")]
    # A mod folder (`flow/mods/<name>`) is one suite label for the `*.test.ts` files inside it.
    repo = HERE.parent
    mod_tests = [
        str((Path(d) / f).relative_to(repo))
        for x in suites
        if (Path(repo) / x).is_dir()
        for d, _, files in os.walk(Path(repo) / x)
        for f in files
        if f.endswith(".test.ts")
    ]
    assert mod_tests, suites
    suites = [x for x in suites if not (Path(repo) / x).is_dir()] + mod_tests
    assert len(suites) > 50, suites
    got = run_size(newdir, dict.fromkeys(suites, 1))
    assert got == (40, "under size threshold (0 < 300)\n"), got


# A pure rename carries no churn, not a 400-line delete plus a 400-line add, and the paths after
# it still parse (`-z` writes a rename's two paths as fields of their own).
def test_pure_rename_carries_no_churn(newdir):
    assert run_size(
        newdir, {"z.py": 10}, base_files={"big.py": 400}, moves=[("big.py", "moved.py")]
    ) == (40, "under size threshold (10 < 300)\n")


# A size skip answers before any usage read: with a stale cache any read would run `agy`, and
# it never runs. The labelled control proves the marker does appear when the read happens.
@pytest.mark.parametrize(
    "labels, want_status, want_called",
    [
        pytest.param({}, 40, False, id="size skip reads no usage"),
        pytest.param(
            {"1": ["needs-gemini"]}, 30, True, id="labelled control reads usage"
        ),
    ],
)
def test_size_skip_answers_before_any_usage_read(
    newdir, labels, want_status, want_called
):
    cwd, env = fake_repo(newdir, {"a.py": 5}, labels=labels, stale=True)
    p = subprocess.run(
        [sys.executable, GATE, "--base", "main", "--tickets", "1"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    called = (Path(env["HOME"]) / "agy-called").exists()
    assert (p.returncode, called) == (want_status, want_called), (
        labels,
        p.returncode,
        p.stdout,
        called,
    )


# Malformed size arguments are unknown (30) with a usage line, never a silent full-size pass.
@pytest.mark.parametrize(
    "bad",
    [
        ["--base", "main"],
        ["--base", "main", "--tickets"],
        ["--tickets", "1"],
        ["--base", "main", "--tickets", "#1"],
        ["--audit", "--base", "main", "--tickets", "1"],
        ["--bogus"],
        ["--help"],
        ["-h"],
        ["--perc"],
        ["--base", "main", "--tickets", "1", "stray"],
        ["--percent", "--audit"],
        ["--percent", "--base", "main", "--tickets", "1"],
        ["stray"],
        ["--audit", "--audit"],
        ["--base", "main", "--tickets", "1", "--tickets", "2"],
        ["--base", "a", "--tickets", "1", "--base", "b"],
    ],
    ids=" ".join,
)
def test_malformed_size_arguments_are_unknown_with_usage(newdir, bad):
    status, out = run(newdir, cache(5), *bad)
    assert status == 30 and out.startswith("usage: gemini-usage-gate.py"), (
        bad,
        status,
        out,
    )


# Flag order is free: the same arguments, tickets first.
def test_flag_order_is_free(newdir):
    cwd, env = fake_repo(newdir, {"a.py": 5000})
    p = subprocess.run(
        [sys.executable, GATE, "--tickets", "1", "2", "--base", "main"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (p.returncode, "5%" in p.stdout) == (0, True), (p.returncode, p.stdout)


# A usage refusal names its cause, after the usage line.
def test_usage_refusal_names_its_cause(newdir):
    status, out = run(newdir, cache(5), "--base", "main", "--tickets", "#1")
    assert status == 30 and "not a ticket number: '#1'" in out, (status, out)


# A base git cannot resolve is unknown, never a size verdict either way, and the line names git's
# own error rather than a usage read that never happened.
def test_unresolvable_base_is_unknown(newdir):
    status, out = run_size(newdir, {"a.py": 5}, base="nope")
    assert (
        status == 30
        and out.startswith("size check failed: `git diff")
        and "nope" in out
    ), (status, out)


# A diff with no files at all is HEAD sitting at the base — the wrong checkout — never a 0-line PR.
def test_empty_diff_is_the_wrong_checkout(newdir):
    status, out = run_size(newdir, {})
    assert (status, out) == (
        30,
        "size check failed: main...HEAD changes no files — run from the PR's workspace\n",
    ), (status, out)


# A missing `gh` is a size check that failed too, never `gemini usage unknown` for a read that never ran.
def test_missing_gh_is_a_failed_size_check(newdir):
    cwd, env = fake_repo(newdir, {"a.py": 5})
    (Path(env["HOME"]) / "bin" / "gh").unlink()
    p = subprocess.run(
        [sys.executable, GATE, "--base", "main", "--tickets", "1"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (
        p.returncode == 30
        and p.stdout.startswith("size check failed: ")
        and "'gh'" in p.stdout
    ), p.stdout


# --- No launch without a login (#2252) -----------------------------------------------------------

NOT_LOGGED_IN = "agy not logged in: no refresh token in ~/.gemini/antigravity-cli/antigravity-oauth-token"


def run_login(newdir, token, *args, live=None, cache_content=None):
    """(exit status, stdout, calls, the cache path) of one gate run under a temporary HOME holding a
    recording stub `agy`, with a token file when `token` (the refresh token text, or None for no
    file)."""
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    if token is not None:
        write_agy_token(d, token)
    if cache_content is not None:
        put_cache(d, cache_content)
    env = {"HOME": str(d), "PATH": str(bindir)}
    env["FAKE_AGY"] = json.dumps(reply(buckets(weekly=12)) if live is None else live)
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    called = d / "agy-called"
    calls = called.read_text().splitlines() if called.exists() else []
    return p.returncode, p.stdout, calls, d / CACHE_REL


def test_refresh_without_a_login_starts_no_agy_and_says_why(newdir):
    status, out, calls, cache_path = run_login(newdir, None, "--refresh")
    assert (status, out, calls) == (30, NOT_LOGGED_IN + "\n", [])
    assert not cache_path.exists()


def test_refresh_with_an_empty_refresh_token_starts_no_agy(newdir):
    status, out, calls, _ = run_login(newdir, "", "--refresh")
    assert (status, out, calls) == (30, NOT_LOGGED_IN + "\n", [])


def test_refresh_with_a_login_makes_one_usage_call_and_writes_the_cache(newdir):
    status, out, calls, cache_path = run_login(newdir, "r-token", "--refresh")
    assert (status, out) == (0, "gemini usage cache refreshed\n")
    assert len(calls) == 1 and json.loads(calls[0])[:2] == ["-p", "/usage"], calls
    written = json.loads(cache_path.read_text())
    assert written["buckets"]["gemini-weekly"]["remaining_fraction"] == 0.88


def test_refresh_ignores_the_kill_switch_so_the_cell_stays_fed(newdir):
    d = newdir()
    (d / SWITCH_REL).parent.mkdir(parents=True)
    (d / SWITCH_REL).touch()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    p = subprocess.run(
        [sys.executable, GATE, "--refresh"],
        env={
            "HOME": str(d),
            "PATH": str(bindir),
            "FAKE_AGY": json.dumps(reply(buckets())),
        },
        capture_output=True,
        text=True,
    )
    assert (p.returncode, (d / CACHE_REL).exists()) == (0, True), p.stdout


def test_a_refresh_agy_cannot_answer_is_30_and_leaves_the_cache_alone(newdir):
    status, out, calls, cache_path = run_login(
        newdir, "r", "--refresh", live={"status": "ERROR"}
    )
    assert status == 30 and "no fresh weekly reading" in out, out
    assert len(calls) == 1 and not cache_path.exists()


def test_a_refresh_whose_cache_write_failed_is_30_even_beside_an_older_cache(newdir):
    """An older cache under the 30-minute TTL would read as fresh: the write itself is checked."""
    d = newdir()
    older = put_cache(d, cache(5, fetched=time.time() - 900))
    older.parent.chmod(
        0o500
    )  # the directory takes no new file, so the atomic write fails
    try:
        bindir = d / "bin"
        bindir.mkdir()
        install_agy(bindir)
        write_agy_token(d)
        p = subprocess.run(
            [sys.executable, GATE, "--refresh"],
            env={
                "HOME": str(d),
                "PATH": str(bindir),
                "FAKE_AGY": json.dumps(reply(buckets())),
            },
            capture_output=True,
            text=True,
        )
    finally:
        older.parent.chmod(0o700)
    assert (p.returncode, "was not written" in p.stdout) == (30, True), p.stdout


def test_refresh_takes_no_other_flag(newdir):
    status, out, calls, _ = run_login(newdir, "r", "--refresh", "--audit")
    assert status == 30 and "unsupported combination" in out and calls == []


def test_a_launch_gate_with_no_reading_and_no_login_says_not_logged_in(newdir):
    status, out, calls, _ = run_login(newdir, None)
    assert (status, out, calls) == (30, NOT_LOGGED_IN + "\n", [])


def test_a_fresh_cache_answers_even_without_a_login(newdir):
    status, out, calls, _ = run_login(newdir, None, cache_content=cache(5))
    assert (status, calls) == (0, []) and "5%" in out


def test_the_gates_agy_runs_with_browser_stubs_first_on_path(newdir):
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    agy = bindir / "agy"
    agy.write_text(
        f"#!{sys.executable}\nimport os, json, subprocess\n"
        "first = os.environ['PATH'].split(os.pathsep)[0]\n"
        "rc = subprocess.run([os.path.join(first, 'xdg-open'), 'u']).returncode\n"
        f"open({str(d / 'seen')!r}, 'w').write(json.dumps([first, rc]))\n"
        "raise SystemExit(1)\n"
    )
    agy.chmod(0o755)
    write_agy_token(d)
    subprocess.run(
        [sys.executable, GATE, "--refresh"],
        env={"HOME": str(d), "PATH": str(bindir)},
        capture_output=True,
        text=True,
    )
    first, rc = json.loads((d / "seen").read_text())
    assert (Path(first).name.startswith("agy-stubs-"), rc) == (True, 1), (first, rc)


# A failed live reading says which failure it was (#2298): the run budget's refusal lists these.
def gate_module():
    spec = importlib.util.spec_from_file_location("gemini_gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate


def live_home(monkeypatch, d, live=None, agy="fake", login=True):
    """This process pointed at a temporary HOME under `d` whose only `agy` is `agy`: "fake" (it
    answers `live`, and fails with exit 1 when `live` is None), None for no `agy`, or a script."""
    d.mkdir(exist_ok=True)
    bindir = d / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "agy").unlink(missing_ok=True)
    if agy == "fake":
        install_agy(bindir)
    elif agy is not None:
        (bindir / "agy").write_text(agy)
        (bindir / "agy").chmod(0o755)
    if login:
        write_agy_token(d)
    monkeypatch.setenv("HOME", str(d))
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.delenv("FAKE_AGY", raising=False)
    if live is not None:
        monkeypatch.setenv(
            "FAKE_AGY", live if isinstance(live, str) else json.dumps(live)
        )


EXPIRED = bucket("gemini-weekly", 5, "2020-01-01T00:00:00Z")
FAILURES = {
    "launch error": ({"agy": None}, "cannot launch `agy`: [Errno 2]"),
    "refused launch": ({"login": False}, "launch refused: agy not logged in"),
    "timeout": ({"agy": "#!/bin/sh\nexec /bin/sleep 30\n"}, "timed out after 0.5s"),
    "non-zero exit": ({}, "`agy -p /usage` exited 1"),
    "non-SUCCESS": ({"live": {"status": "ERROR"}}, "replied with status 'ERROR'"),
    "unparseable": ({"live": "not json"}, "unparseable reply"),
    "no weekly bucket": (
        {"live": reply([bucket("gemini-5h", 0)])},
        "no gemini-weekly bucket",
    ),
    "expired weekly bucket": (
        {"live": reply([EXPIRED])},
        "no current reading in gemini-weekly: remaining_fraction 0.95, "
        "reset_time '2020-01-01T00:00:00Z'",
    ),
}


def failure_of(gate, call):
    with pytest.raises(gate.agy_session().UsageUnread) as caught:
        call()
    return str(caught.value)


@pytest.mark.parametrize("case", FAILURES)
def test_live_reading_names_its_failure(monkeypatch, tmp_path, case):
    setup, want = FAILURES[case]
    live_home(monkeypatch, tmp_path, **setup)
    gate = gate_module()
    gate.AGY_TIMEOUT = 0.5 if case == "timeout" else 30
    for call in (lambda: gate.reading(live_only=True), gate.live_windows):
        why = failure_of(gate, call)
        assert want in why, f"{case}: {why!r}"
        others = [text for name, (_, text) in FAILURES.items() if name != case]
        assert not [t for t in others if t in why], f"{case} reads as another: {why!r}"


def test_cached_path_stays_none_on_a_failed_reading(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path)  # `agy` exits 1
    gate = gate_module()
    assert gate.reading() is None, "missing cache"
    put_cache(tmp_path, cache(10, fetched=time.time() - DAY))
    assert gate.reading() is None, "stale cache"


def test_three_failed_readings_are_named_in_the_unmetered_refusal(
    monkeypatch, tmp_path
):
    gate = gate_module()
    session = gate.agy_session()
    budget = session.Budget(
        15, (7.0, time.time() + DAY), lambda: gate.reading(live_only=True), 0
    )
    cases = ["non-zero exit", "unparseable", "no weekly bucket"]
    refusals = []
    for k, case in enumerate(cases):
        live_home(monkeypatch, tmp_path / str(k), **FAILURES[case][0])
        refusals.append(budget.take())
    assert refusals[:2] == [None, None], refusals
    assert isinstance(refusals[2], session.Unmetered), refusals
    text = str(refusals[2])
    at = [text.find(FAILURES[case][1]) for case in cases]
    assert -1 not in at and at == sorted(at), text
    assert "no reading" not in text, text


def test_refresh_names_why_the_live_reading_failed(newdir):
    status, out = run(newdir, None, "--refresh")
    assert_gate((status, out), 30, "`agy -p /usage` exited 1")
