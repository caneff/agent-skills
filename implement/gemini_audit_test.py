"""Tests for `gemini-audit.py`: the weekly Gemini audit's run, from the
usage gate through the ledger row, and the audit mark it reads and moves. Every
test drives the command line against a fabricated repo, ledger, usage cache,
audit log and `gh`, with `--dry-run` in place of the `agy` launch, so nothing
reaches the real ~/.cache, the real kill switch, GitHub or the Gemini quota."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from gemini_audit_fixtures import AuditEnv, skip_row
from gemini_usage_fixtures import install_agy, write_agy_settings

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "gemini-audit.py"

FINDINGS_OUT = """Verdict: needs-attention

Findings:
- [high] The gate reads an absent answer as a pass (a:3-9)
- [medium] A helper nobody calls (g)
- [low] A finding that names no file

Next steps:
- fix them
"""


@pytest.fixture
def case(tmp_path):
    return AuditEnv(tmp_path)


@pytest.fixture
def dry(case):
    """`case` with three merges, two of them skipped in the ledger (the middle one had its gate pass)."""
    case.size = case.merge(101, 11, "a", "2026-09-26T12:00:00+00:00")
    case.merge(102, 12, "b", "2026-09-27T12:00:00+00:00")  # its gate pass ran
    case.ceiling = case.merge(104, 14, "c", "2026-09-29T12:00:00+00:00")
    case.write_ledger([skip_row(11, "size"), skip_row(14, "ceiling")])
    case.span = f"{case.root}..{case.ceiling}"
    return case


def test_the_kill_switch_stops_the_run_and_records_a_skip_row(case):
    case.write_ledger([skip_row(11, "size")])
    case.merge(101, 11, "a", "2026-09-26T12:00:00+00:00")
    case.kill_switch()
    r = case.run_audit()
    assert r.returncode == 20, r.stderr
    assert "gemini reviews off" in r.stdout
    [row] = case.rows()
    assert "gemini reviews off" in row["skip_reason"]
    assert not (case.tmp / "agy-called").exists(), "agy ran under the kill switch"
    assert not list(case.cache.glob("gemini-audit-*.json")), (
        "a stopped audit has no record"
    )


def test_an_unknown_usage_reading_stops_the_run_and_records_a_skip_row(case):
    case.usage.unlink()
    r = case.run_audit()
    assert r.returncode == 30, r.stderr
    [row] = case.rows()
    assert "gemini usage unknown" in row["skip_reason"]
    assert (case.tmp / "agy-called").exists(), "the live read missed the stub"


def test_usage_above_the_reserve_ceiling_does_not_stop_the_audit(case):
    case.set_usage(95)  # a PR pass stops at 70 %; the audit may spend the reserve
    r = case.run_audit()
    assert r.returncode == 3, r.stdout + r.stderr


def test_nothing_skipped_since_the_mark_stops_the_run_and_records_a_skip_row(case):
    case.write_ledger([skip_row(11, "size")])
    merged = case.merge(101, 11, "a", "2026-09-26T12:00:00+00:00")
    case.set_mark(f"- skills: 2026-09-27 {merged}")  # already audited
    r = case.run_audit()
    assert r.returncode == 3, r.stderr
    assert "no skipped PRs since the mark" in r.stdout
    assert (
        "audited nothing: the range since the mark is empty, so no PR was reviewed"
        in r.stdout
    )
    [row] = case.rows()
    assert row["skip_reason"] == "empty"


def test_only_left_out_tickets_stop_as_unmatched_never_as_empty(case):
    case.write_ledger([skip_row(11, "size")])
    case.merge(101, 11, "a", "2026-09-26T12:00:00+00:00")
    case.merge(
        102, 11, "b", "2026-09-27T12:00:00+00:00"
    )  # two merges close #11: undated
    r = case.run_audit()
    assert r.returncode == 6, r.stdout + r.stderr
    [row] = case.rows()
    assert row["skip_reason"] == "left out, unaudited: ticket #11"


def test_two_mark_lines_for_one_repo_stop_the_run(case):
    case.set_mark(f"- skills: 2026-09-01 {case.root}\n- skills: 2026-09-02 {case.root}")
    r = case.run_audit()
    assert r.returncode == 2, r.stdout
    assert "2 audit marks for skills" in r.stderr


def test_a_repo_with_no_mark_line_stops_and_names_the_line_to_write(case):
    case.set_mark("- sudokupad-art: 2026-09-01 " + "0" * 40)
    r = case.run_audit()
    assert r.returncode == 2, r.stdout
    assert "no audit mark for skills" in r.stderr
    assert "gemini-audit.py mark --sha" in r.stderr
    [row] = case.rows()
    assert "no audit mark for skills" in row["skip_reason"]


def test_a_clean_run_records_the_range_and_its_prs_and_says_no_findings(dry):
    r = dry.run_audit()
    assert r.returncode == 0, r.stderr
    assert f"audit range {dry.span}: PR #101, PR #104" in r.stdout
    assert "no material findings" in r.stdout
    rec = dry.record()
    assert (rec["prs"], rec["range"], rec["status"]) == ([101, 104], dry.span, 0)
    [row] = dry.rows()
    assert (row["prs"], row["range"]) == ([101, 104], dry.span)
    assert row["status"]["fields"]["findings"]["status"] == "known"


def test_the_brief_renders_every_audited_ticket_then_the_controller_appendix(dry):
    dry.issues["14"]["comments"] = [
        {
            "author": {"login": "caneff"},
            "createdAt": "2026-09-28T00:00:00Z",
            "isMinimized": False,
            "body": "Also cover d.",
        }
    ]
    assert dry.run_audit().returncode == 0
    [brief] = dry.cache.glob("gemini-audit-*-brief.md")
    text = brief.read_text()
    order = [
        text.index(s)
        for s in (
            "Ticket 11 asks for a.",
            "Ticket 14 asks for c.",
            "> Also cover d.",
            "## Controller context",
            "**Open sibling branches.**",
            "**Posture.**",
        )
    ]
    assert order == sorted(order), text
    assert "Ticket 12" not in text, "a PR that had its gate pass is not briefed"
    assert dry.record()["body_sha256"] == hashlib.sha256(brief.read_bytes()).hexdigest()


def test_findings_print_with_the_audited_prs_that_touched_their_file(dry):
    out = dry.tmp / "findings.out"
    out.write_text(FINDINGS_OUT)
    r = dry.run_audit("--simulate-out", out)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert (
        "finding 1 [high] The gate reads an absent answer as a pass (a) — PR #101 ticket #11"
        in lines
    )
    assert (
        "finding 2 [medium] A helper nobody calls (g) — no audited PR touched g"
        in lines
    )
    assert "finding 3 [low] A finding that names no file () — names no file" in lines
    [row] = dry.rows()
    assert len(row["findings"]) == 3


def test_a_run_that_exits_non_zero_is_a_refusal_and_the_mark_stays(dry):
    r = dry.run_audit("--simulate-status", "1")
    assert r.returncode == 4, r.stdout
    assert "refused" in r.stdout
    assert "the audit mark does not move" in r.stderr
    [row] = dry.rows()
    assert row["status"]["fields"]["findings"]["status"] == "refused"
    assert f"- skills: 2026-09-01 {dry.root}" in dry.audit_log.read_text()


def test_output_that_reads_as_no_findings_section_stops_unreadable(dry):
    out = dry.tmp / "garbled.out"
    out.write_text("Gemini crashed halfway\n")
    r = dry.run_audit("--simulate-out", out)
    assert r.returncode == 5, r.stdout
    assert "read it yourself" in r.stdout
    assert f"gemini-audit.py mark --sha {dry.ceiling}" in r.stdout, (
        "its findings are filed too"
    )
    [row] = dry.rows()
    assert row["status"]["fields"]["findings"]["status"] == "unknown"


def test_a_ticket_gh_cannot_read_stops_before_the_launch(dry):
    del dry.issues["14"]
    r = dry.run_audit()
    assert r.returncode == 2, r.stdout
    assert not list(dry.cache.glob("gemini-audit-*.json")), (
        "nothing launched, so no record"
    )
    [row] = dry.rows()
    assert "ticket #14" in row["skip_reason"]


def test_a_ticket_no_single_merge_closes_is_printed_as_left_out(dry):
    dry.write_ledger(
        [skip_row(11, "size"), skip_row(14, "ceiling"), skip_row(99, "size")]
    )
    r = dry.run_audit()
    assert r.returncode == 0, r.stderr
    assert "left out: ticket #99, not in this audit" in r.stdout
    assert dry.record()["left_out"] == [99]


def test_a_missing_tool_stops_with_a_row_not_a_traceback(dry):
    for tool in ("git", "python3"):  # everything else, `jq` included, is off PATH
        (dry.bin / tool).symlink_to(
            subprocess.run(
                ["which", tool], capture_output=True, text=True
            ).stdout.strip()
        )
    dry.env["PATH"] = str(dry.bin)
    r = dry.run_audit()
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    [row] = dry.rows()
    assert "jq" in row["skip_reason"]


def test_simulate_flags_without_dry_run_refuse_rather_than_launch(dry):
    r = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "run",
            "--ledger",
            dry.ledger,
            "--cache",
            dry.cache,
            "--log",
            dry.audit_log,
            "--simulate-status",
            "0",
        ],
        cwd=dry.repo,
        env=dry.env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2
    assert "are for --dry-run" in r.stderr
    assert dry.rows() == [], "refused before the gate: nothing ran, nothing recorded"


def test_a_dry_run_refuses_to_default_to_the_real_ledger(dry):
    r = subprocess.run(
        [sys.executable, SCRIPT, "run", "--dry-run", "--cache", dry.cache],
        cwd=dry.repo,
        env=dry.env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2
    assert "--dry-run needs --ledger and --cache" in r.stderr


def test_mark_moves_this_repos_line_and_leaves_the_others(case):
    other = "- sudokupad-art: 2026-09-01 " + "0" * 40
    case.set_mark(f"- skills: 2026-09-01 {case.root}\n{other}")
    newest = case.merge(104, 14, "c", "2026-09-29T12:00:00+00:00")
    r = case.mark("--sha", newest, "--date", "2026-10-09")
    assert r.returncode == 0, r.stderr
    text = case.audit_log.read_text()
    assert f"- skills: 2026-10-09 {newest}\n{other}\n" in text
    assert case.root not in text


def test_the_next_run_starts_after_the_moved_mark(case):
    case.merge(101, 11, "a", "2026-09-26T12:00:00+00:00")
    newest = case.merge(104, 14, "c", "2026-09-29T12:00:00+00:00")
    case.write_ledger([skip_row(11, "size"), skip_row(14, "ceiling")])
    assert case.run_audit().returncode == 0
    assert case.mark("--sha", newest).returncode == 0
    r = case.run_audit()
    assert r.returncode == 3, r.stdout


def test_mark_refuses_a_sha_that_does_not_descend_from_the_current_mark(case):
    newest = case.merge(104, 14, "c", "2026-09-29T12:00:00+00:00")
    case.set_mark(f"- skills: 2026-09-30 {newest}")
    r = case.mark("--sha", case.root)
    assert r.returncode == 2
    assert "does not descend from the current mark" in r.stderr
    assert newest in case.audit_log.read_text()


def test_mark_refuses_a_sha_that_is_not_a_commit_here(case):
    case.set_mark(
        "- sudokupad-art: 2026-09-01 " + "0" * 40
    )  # no skills line, so no descent check
    r = case.mark("--sha", "f" * 40)
    assert r.returncode == 2
    assert "is not a commit in this checkout" in r.stderr
    assert "- skills:" not in case.audit_log.read_text()


def test_mark_refuses_a_date_the_next_run_could_not_read(case):
    r = case.mark("--sha", case.root, "--date", "Oct 9")
    assert r.returncode == 2
    assert "--date" in r.stderr
    assert f"- skills: 2026-09-01 {case.root}" in case.audit_log.read_text()


def test_mark_refuses_to_pick_between_two_lines_for_one_repo(case):
    twice = f"- skills: 2026-09-01 {case.root}\n- skills: 2026-09-02 {case.root}"
    case.set_mark(twice)
    r = case.mark("--sha", case.root)
    assert r.returncode == 2
    assert "2 audit marks for skills" in r.stderr
    assert twice in case.audit_log.read_text()


def test_mark_adds_a_line_for_a_repo_never_audited(case):
    other = "- sudokupad-art: 2026-09-01 " + "0" * 40
    case.set_mark(other)
    r = case.mark("--sha", case.root, "--date", "2026-10-03")
    assert r.returncode == 0, r.stderr
    assert f"{other}\n- skills: 2026-10-03 {case.root}\n" in case.audit_log.read_text()


# -- the launch through a stub `agy` --------------------------------------------

FINDING = {
    "severity": "high",
    "title": "The gate reads an absent answer as a pass",
    "file": "c",
    "lines": "1",
    "body": "why",
}


@pytest.fixture
def live(dry):
    """`dry` with the review stub as `agy`; `dry.live()` runs without `--dry-run`."""
    install_agy(dry.bin)

    def run(*extra, mode="ok", findings=(FINDING,)):
        env = {"FAKE_MODE": mode, "FAKE_REVIEW": json.dumps(list(findings))}
        return dry.run_audit(*extra, dry=False, env=env)

    dry.live = run
    return dry


def sent_to_agy(case):
    return json.loads((case.tmp / "agy-review.json").read_text())


def test_a_launched_audit_reviews_the_whole_range_and_attributes_its_finding(live):
    r = live.live()
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        "finding 1 [high] The gate reads an absent answer as a pass (c) — PR #104 ticket #14"
    ) in r.stdout
    assert f"mark --sha {live.ceiling}" in r.stdout
    seen = sent_to_agy(live)
    material = "".join(seen["sent"])
    assert "Ticket 11 asks for a." in material and "Ticket 14 asks for c." in material
    assert f"===== DIFF {live.root}...{live.ceiling} =====" in material
    assert "+Work for 14 (#104)" in material
    assert seen["cwd"] != str(live.repo), "agy ran in the audited checkout"
    record = live.record()
    assert record["status"] == 0 and record["dry_run"] is False
    assert record["tokens"]["cached_input"] == 7000
    [row] = live.rows()
    assert row["session_tokens"] == record["tokens"]
    assert [f["title"] for f in row["findings"]] == [FINDING["title"]]


def test_a_range_too_big_for_one_message_is_split_and_arrives_whole(live):
    big = "".join(f"line {i:07}\n" for i in range(40_000))
    (live.repo / "big").write_text(big)
    live.git("add", "big")
    live.git(
        "commit",
        "-q",
        "-m",
        "Work for 15 (#105)\n\nCloses #15\n",
        date="2026-09-30T00:00:00+00:00",
    )
    live.issues["15"] = {"body": "Ticket 15.", "comments": []}
    live.write_ledger([skip_row(15, "size")])
    r = live.live(findings=())
    assert r.returncode == 0, r.stdout + r.stderr
    sent = sent_to_agy(live)["sent"]
    assert len(sent) > 1
    assert max(len(m.encode()) for m in sent) <= 180_000
    material = "".join(sent)
    assert "+line 0000000" in material and "+line 0039999" in material


@pytest.mark.parametrize(
    "mode, extra, why",
    [
        ("empty", (), "empty answer"),
        ("slow", ("--timeout-seconds", "1"), "1s print timeout"),
        ("nosentinel", (), "did not see everything"),
        ("cut", (), "does not hold message 1 whole"),
        ("error", (), "model overloaded"),
    ],
)
def test_a_run_with_no_reading_is_a_refused_audit_never_zero_findings(
    live, mode, extra, why
):
    r = live.live(*extra, mode=mode, findings=())
    assert r.returncode == 4, r.stdout + r.stderr
    assert "the audit mark does not move" in r.stderr
    assert "no material findings" not in r.stdout
    assert "next:" not in r.stdout
    [out] = live.cache.glob("gemini-audit-*.out")
    assert why in out.read_text()
    [row] = live.rows()
    assert row["status"]["fields"]["findings"]["status"] == "refused"


def test_an_audit_without_the_deny_rules_is_refused_and_never_calls_agy(live):
    write_agy_settings(live.tmp, ["command(*)"])
    r = live.live(findings=())
    assert r.returncode == 4, r.stdout + r.stderr
    [out] = live.cache.glob("gemini-audit-*.out")
    assert "write_file(*)" in out.read_text()
    assert not (live.tmp / "agy-review.json").exists()
    [row] = live.rows()
    assert row["status"]["fields"]["findings"]["status"] == "refused"


def test_an_audit_without_a_login_is_refused_and_never_calls_agy(live):
    (live.tmp / ".gemini/antigravity-cli/antigravity-oauth-token").unlink()
    r = live.live(findings=())
    assert r.returncode == 4, r.stdout + r.stderr
    [out] = live.cache.glob("gemini-audit-*.out")
    assert "agy not logged in: no refresh token in" in out.read_text()
    assert not (live.tmp / "agy-called").exists()
    [row] = live.rows()
    assert row["status"]["fields"]["findings"]["status"] == "refused"


def test_agys_quota_error_is_capped_not_a_refused_run(live):
    r = live.live(mode="quota")
    assert r.returncode == 20, r.stdout + r.stderr
    assert "agy quota reached" in r.stdout
    [row] = live.rows()
    assert "agy quota reached" in row["skip_reason"]
    assert not list(live.cache.glob("gemini-audit-*.json"))


def test_a_proceeding_audit_prints_the_gates_line_with_the_weekly_reset(case):
    r = case.run_audit()
    assert r.returncode == 3, r.stdout + r.stderr
    assert "gemini usage 40% — ok, resets " in r.stdout


# -- the ticket read, over the issue module's in-memory adapter (#1786) --------


def _gemini_audit_module():
    import importlib.util

    sys.path.insert(0, str(HERE.parent / "common"))
    spec = importlib.util.spec_from_file_location("gemini_audit_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_default_audit_log_exists_and_carries_this_repos_mark():
    mod = _gemini_audit_module()
    assert re.fullmatch(r"[0-9a-f]{40}", mod.read_mark(mod.AUDIT_LOG, "skills"))


def test_render_ticket_feeds_the_trackers_body_and_comments_to_the_program():
    mod = _gemini_audit_module()
    import tracker

    t = tracker.MemoryTracker(
        [
            {
                "number": 9,
                "state": "open",
                "labels": [],
                "body": "the body",
                "comments": [{"body": "later"}],
            }
        ]
    )
    assert (
        mod.render_ticket("o/r", 9, '.body, (.comments[] | "+" + .body)', tracker=t)
        == "the body\n+later\n"
    )


def test_render_ticket_stops_when_the_tracker_cannot_read_the_ticket():
    mod = _gemini_audit_module()
    import tracker

    with pytest.raises(mod.Stop, match="gh could not read ticket #9"):
        mod.render_ticket("o/r", 9, ".body", tracker=tracker.MemoryTracker())
