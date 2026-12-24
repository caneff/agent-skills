"""A night on the local seam: green, red with its ticket and selector verdicts,
inconclusive and refused. Harness and seam: `backstop_sandbox`.
"""

import json

import pytest
from backstop_sandbox import (
    AGENTS,
    BACKSTOP,
    HERE,
    failed_night,
    listed,
    read,
    red_night,
    verdict_lines,
    write,
)
from seam_listing import reuse_text


def test_green_advances_last_green_to_origin_tip(sb):
    first = sb.git(sb.repo, "rev-parse", "HEAD")
    assert sb.run("green").returncode == 0
    assert sb.last_green() == first
    tip = sb.commit("feature (#7)", {"f": "x\n"})
    out = sb.run("green")
    assert out.returncode == 0, out.stderr
    assert sb.last_green() == tip
    assert sb.tickets() == [] and sb.notes() == []


def test_red_files_one_ticket_naming_suites_and_merges_and_notifies(sb):
    green, merges = red_night(sb)
    failed_night(sb)
    assert sb.last_green() == green, "a red night never advances the record"
    (ticket,) = sb.tickets()
    assert sorted(ticket["labels"]) == ["bug", "ready-for-agent"]
    body = ticket["body"]
    assert "b/b.test.sh" in body and "a/a_test.py" not in body
    assert "feature (#7)" in body and "fix (#8)" in body and "init" not in body
    assert merges[-1] in body and green in body
    (note,) = sb.notes()
    assert "red" in note and "me/repo" in note and "issues/1" in note


def test_repeat_red_on_open_backstop_ticket_files_nothing_new(sb):
    red_night(sb)
    failed_night(sb)
    failed_night(sb, said="still red: b/b.test.sh")
    assert len(sb.tickets()) == 1
    assert (
        len(sb.notes()) == 2 and "#1" in sb.notes()[1] and "still red" in sb.notes()[1]
    )


def test_red_with_a_new_failing_suite_files_again(sb):
    red_night(sb)
    failed_night(sb)
    failed_night(sb, "red2", "a/a_test.py, b/b.test.sh failing at")
    _first, second = sb.tickets()
    assert "a/a_test.py" in second["body"] and "b/b.test.sh" in second["body"]


def test_closed_backstop_ticket_does_not_hold_a_new_one(sb):
    red_night(sb)
    failed_night(sb)
    state = sb.gh_state()
    state["issues"][0]["state"] = "closed"
    sb.save(state)
    failed_night(sb)
    assert len(sb.tickets()) == 2


def assert_inconclusive(sb, out, green, why):
    assert out.returncode == 2, out.stderr
    assert sb.last_green() == green, "an inconclusive night is never recorded green"
    assert sb.tickets() == []
    (note,) = sb.notes()
    assert "inconclusive" in note and why in note, note


@pytest.mark.parametrize(
    "files, why",
    [
        (
            {"AGENTS.md": AGENTS.format(seam="sh missing-seam.sh")},
            "names no `FAIL <suite>` line",
        ),
        (
            {"AGENTS.md": "# Repo\n\n## End-to-end seam\n\n- **Blind to**: nothing\n"},
            "declares no `Seam` line",
        ),
        ({"AGENTS.md": "# Repo\n"}, "has no `## End-to-end seam` section"),
    ],
)
def test_seam_that_could_not_start_is_inconclusive(sb, files, why):
    assert sb.run("green").returncode == 0
    green = sb.last_green()
    sb.commit("break the seam (#9)", files)
    assert_inconclusive(sb, sb.run("green"), green, why)


@pytest.mark.parametrize(
    "seam, why",
    [
        ("garbled", "names no `FAIL <suite>` line"),
        ("silent", "printed nothing"),
        ("contradiction", "exited 0 but its log names failing suites"),
    ],
)
def test_unreadable_result_is_inconclusive(sb, seam, why):
    assert sb.run("green").returncode == 0
    green = sb.last_green()
    sb.commit("feature (#7)", {"f": "x\n"})
    assert_inconclusive(sb, sb.run(seam), green, why)


def test_ticket_that_could_not_be_filed_is_notified_and_exits_3(sb):
    red_night(sb)
    out = sb.run("red", extra={"FAIL_VERB": "create"})
    assert out.returncode == 3
    assert sb.tickets() == []
    (note,) = sb.notes()
    assert "no ticket filed" in note and "b/b.test.sh" in note


def test_notifier_that_fails_exits_3(sb):
    red_night(sb)
    out = sb.run("red", extra={"NOTIFY_LOG": str(sb.tmp / "no-such-dir" / "log")})
    assert out.returncode == 3 and "notification not sent" in out.stderr
    assert len(sb.tickets()) == 1


def test_suite_in_a_merged_listing_is_a_hit(sb):
    red_night(sb)
    sb.set(
        prs={
            "7": [listed("a/a_test.py")],
            "8": ["selector: not checked: x", listed("b/b.test.sh")],
        }
    )
    failed_night(sb)
    (ticket,) = sb.tickets()
    assert verdict_lines(ticket["body"]) == ["- `b/b.test.sh`: hit, selected by #8"]
    assert sb.misses() == []


def test_suite_in_no_merged_listing_is_a_miss_and_counted(sb):
    red_night(sb)
    sb.set(
        prs={"7": [listed("a/a_test.py")], "8": [listed("c/c_test.py", "a/a_test.py")]}
    )
    failed_night(sb)
    (ticket,) = sb.tickets()
    assert verdict_lines(ticket["body"]) == [
        "- `b/b.test.sh`: miss, selected by none of #7, #8"
    ]
    assert sb.misses() == ["b/b.test.sh"]
    assert "1 selector miss on record" in sb.notes()[0]


def test_repeat_red_night_counts_its_miss_once(sb):
    red_night(sb)
    sb.set(prs={"7": [listed("a/a_test.py")], "8": [listed("a/a_test.py")]})
    failed_night(sb)
    failed_night(sb, said="still red: b/b.test.sh")
    assert sb.misses() == ["b/b.test.sh"]


@pytest.mark.parametrize(
    "prs, why",
    [
        ({"7": [listed("a/a_test.py")]}, "#8 has no `selector:` listing"),
        (
            {"7": [listed("a/a_test.py")], "8": ["selector: clean"]},
            "#8 has no `selector:` listing",
        ),
        (
            {
                "7": [listed("a/a_test.py")],
                "8": [listed("b/b.test.sh"), "selector: not checked: gone"],
            },
            "#8 has no `selector:` listing",
        ),
    ],
)
def test_a_merge_with_no_readable_listing_makes_an_absent_suite_unknown(sb, prs, why):
    red_night(sb)
    sb.set(prs=prs)
    failed_night(sb)
    (ticket,) = sb.tickets()
    (line,) = verdict_lines(ticket["body"])
    assert line.startswith("- `b/b.test.sh`: unknown") and why in line, line
    assert sb.misses() == []


def test_unreadable_pr_comments_make_the_suite_unknown(sb):
    red_night(sb)
    sb.set(prs={"7": [listed("a/a_test.py")]}, pr_errors=["8"])
    failed_night(sb)
    (line,) = verdict_lines(sb.tickets()[0]["body"])
    assert line.startswith("- `b/b.test.sh`: unknown") and "#8" in line, line


def test_no_green_on_record_makes_every_suite_unknown(sb):
    sb.commit("feature (#7)", {"f": "x\n"})
    sb.set(prs={"7": [listed("a/a_test.py")]})
    failed_night(sb)
    (line,) = verdict_lines(sb.tickets()[0]["body"])
    assert (
        line.startswith("- `b/b.test.sh`: unknown") and "no green run on record" in line
    ), line


def test_silent_seam_after_npm_ci_output_is_inconclusive(sb):
    """`npm ci` writes to the same log before the seam runs; its output is not
    the seam's, so a seam that exits 0 and prints nothing stays inconclusive."""
    assert sb.run("green").returncode == 0
    green = sb.last_green()
    write(
        sb.bin / "npm",
        "#!/bin/sh\necho 'added 3 packages in 1s'\nmkdir node_modules\necho {} >node_modules/.package-lock.json\n",
        0o755,
    )
    sb.commit("lock (#9)", {"package-lock.json": "{}\n"})
    assert_inconclusive(sb, sb.run("silent"), green, "printed nothing")


def test_repo_owned_by_someone_else_is_refused_before_anything_runs(sb):
    sb.set(login="someone-else")
    out = sb.run("red")
    assert out.returncode == 2, out.stderr
    assert sb.tickets() == [] and sb.last_green() is None
    assert not sb.jobs_log.exists(), "no seam runs on a repo the caller does not own"
    (note,) = sb.notes()
    assert "inconclusive" in note and "is not owned by someone-else" in note, note
    assert "seam could not start" not in note, note


def test_a_repo_whose_owner_is_on_the_owned_list_runs(sb):
    """`chinstrap45` is not the login, but it is on `common/owned-owners.txt` (#2005)."""
    listed = sb.tmp / "hosts" / "github.com" / "chinstrap45" / "repo.git"
    listed.parent.mkdir(parents=True)
    listed.symlink_to(sb.origin)
    sb.git(sb.repo, "remote", "set-url", "origin", listed)
    sb.set(repo="chinstrap45/repo")
    out = sb.run("green")
    assert out.returncode == 0, (out.stdout, out.stderr, sb.notes())
    assert sb.jobs_log.exists(), "the seam ran"


def test_an_unreadable_owned_list_is_refused_as_inconclusive(sb):
    """A lost `common/owned-owners.txt` refuses even the login's own repo (#2005)."""
    wrapper = sb.tmp / "no-list-backstop.py"
    write(
        wrapper,
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(HERE.parent / 'common')!r})\n"
        "import owners\n"
        f"owners.OWNERS_FILE = {str(sb.tmp / 'missing-list')!r}\n"
        f"sys.argv[0] = {BACKSTOP!r}\n"
        f"runpy.run_path({BACKSTOP!r}, run_name='__main__')\n",
    )
    out = sb.run("green", script=wrapper)
    assert out.returncode == 2, out.stderr
    assert not sb.jobs_log.exists(), "no seam runs when ownership cannot be read"
    (note,) = sb.notes()
    assert (
        "inconclusive" in note
        and "ownership could not be read" in note
        and "missing-list" in note
    ), note


def test_an_origin_that_is_not_on_github_is_refused_before_anything_runs(sb):
    """A remote with no `github.com/<owner>/<name>` in it names no repo to file in or to own."""
    elsewhere = sb.tmp / "elsewhere" / "repo.git"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.symlink_to(sb.origin)
    sb.git(sb.repo, "remote", "set-url", "origin", elsewhere)
    out = sb.run("red")
    assert out.returncode == 2, out.stderr
    assert sb.tickets() == [] and sb.last_green() is None
    assert not sb.jobs_log.exists(), "no seam runs on a repo with no GitHub origin"
    (note,) = sb.notes()
    assert "inconclusive" in note and "its origin is not a github.com repo" in note, (
        note
    )


def test_missing_origin_head_is_reported_as_itself(sb):
    sb.git(sb.repo, "remote", "set-head", "origin", "-d")
    out = sb.run("green")
    assert out.returncode == 2, out.stderr
    (note,) = sb.notes()
    assert "origin/HEAD" in note and "seam could not start" not in note, note


def test_an_unexpected_crash_is_an_inconclusive_night_not_a_red_one(sb):
    """A malformed issue-list row (no `number`) raises in the red path."""
    red_night(sb)
    green = sb.last_green()
    sb.set(
        raw={
            "api --paginate": json.dumps(
                [[{"body": '<!-- backstop suites: ["b/b.test.sh"] -->'}]]
            )
        }
    )
    out = sb.run("red")
    assert out.returncode == 2, out.stderr
    assert sb.last_green() == green and sb.tickets() == []
    (note,) = sb.notes()
    assert "inconclusive" in note and "KeyError" in note, note


def test_a_backstop_that_cannot_import_its_neighbours_is_inconclusive(sb):
    """A copy of backstop.py with no drain/ beside it: the import fails."""
    lone = sb.tmp / "lone" / "backstop" / "backstop.py"
    write(lone, read(BACKSTOP))
    out = sb.run("green", script=lone)
    assert out.returncode == 2, out.stderr
    assert sb.last_green() is None and not sb.jobs_log.exists()
    (note,) = sb.notes()
    assert "inconclusive" in note and "could not import" in note, note


def test_a_backstop_night_never_loads_drain(sb):
    """Run the backstop under a wrapper that reports whether `drain` ended up in `sys.modules`;
    the night goes green and drain was never imported."""
    seen = sb.tmp / "modules.txt"
    wrapper = sb.tmp / "wrap.py"
    write(
        wrapper,
        "import runpy, sys\n"
        "try:\n"
        f"    runpy.run_path({BACKSTOP!r}, run_name='__main__')\n"
        "except SystemExit as e:\n"
        "    code = e.code\n"
        f"    open({str(seen)!r}, 'w').write('drain' if 'drain' in sys.modules else 'clean')\n"
        "    raise\n",
    )
    out = sb.run("green", script=wrapper)
    assert out.returncode == 0, out.stderr
    assert read(seen) == "clean"


def test_direct_commits_do_not_make_a_suite_unknown_and_are_listed(sb):
    """A commit naming no PR is the non-code lane (Gate 2): it ran no
    narrowed command and owes no listing."""
    _green, merges = red_night(sb)
    direct = sb.commit("friction: a note", {"n.md": "x\n"})
    sb.set(prs={"7": [listed("a/a_test.py")], "8": [listed("a/a_test.py")]})
    failed_night(sb)
    (ticket,) = sb.tickets()
    assert verdict_lines(ticket["body"]) == [
        "- `b/b.test.sh`: miss, selected by none of #7, #8"
    ]
    direct_section = ticket["body"].split("## Direct commits", 1)[1].split("##", 1)[0]
    assert direct in direct_section and "friction: a note" in direct_section
    assert merges[0] not in direct_section
    assert sb.misses() == ["b/b.test.sh"]


def test_a_commit_citing_an_issue_is_a_direct_commit_not_a_merge(sb):
    """A direct commit's subject may end in an issue number: GitHub says it is
    no pull request, so it is not judged and nothing is left unchecked (#3248)."""
    red_night(sb)
    cites = sb.commit("friction: a note (#2967)", {"n.md": "x\n"})
    sb.set(
        prs={"7": [listed("a/a_test.py")], "8": [listed("a/a_test.py")]},
        no_pr=["2967"],
    )
    failed_night(sb)
    body = sb.tickets()[0]["body"]
    assert verdict_lines(body) == ["- `b/b.test.sh`: miss, selected by none of #7, #8"]
    merged = body.split("## Merges since", 1)[1].split("##", 1)[0]
    direct = body.split("## Direct commits", 1)[1].split("##", 1)[0]
    assert cites in direct and cites not in merged, body
    assert "Cache reuse not checked" not in body and "#2967's comments" not in body


def test_only_direct_commits_since_green_make_the_suite_unknown(sb):
    assert sb.run("green").returncode == 0
    sb.commit("friction: a note", {"n.md": "x\n"})
    failed_night(sb)
    (line,) = verdict_lines(sb.tickets()[0]["body"])
    assert line.startswith("- `b/b.test.sh`: unknown") and "no PR merge" in line, line
    assert sb.misses() == []


# The cache-miss tag (#3079): a failing suite a merge's `cache:` listing names.


def reused(*addresses):
    """The `cache:` section `selector_check.py comment` appends."""
    return "\n\n" + reuse_text(list(addresses))


def verdict_rows(sb):
    path = sb.state_dir / "selector-verdicts-me__repo.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()]


@pytest.mark.parametrize(
    "selected, verdict",
    [
        ("a/a_test.py", "miss, selected by none of #7, #8"),
        ("node b/b.test.mjs", "hit, selected by #7"),
    ],
)
def test_a_failing_suite_a_merge_reused_is_tagged_a_cache_miss_beside_its_verdict(
    sb, selected, verdict
):
    red_night(sb)
    sb.set(
        prs={
            "7": [listed(selected) + reused("b:b.test.mjs")],
            "8": [listed("a/a_test.py") + reused()],
        }
    )
    failed_night(
        sb,
        "red_command",
        said="node b/b.test.mjs failing at",
    )
    (ticket,) = sb.tickets()
    assert verdict_lines(ticket["body"]) == [
        f"- `node b/b.test.mjs`: {verdict}; **cache miss**, reused by #7: "
        "drop `b:b.test.mjs` from the cache allowlist (`tests/cacheable.txt`)"
    ]
    (row,) = verdict_rows(sb)
    assert (row["verdict"], row["cache_miss"]) == (verdict.split(",")[0], True)


def test_a_suite_no_merge_reused_gets_no_cache_tag(sb):
    red_night(sb)
    sb.set(
        prs={
            "7": [listed("a/a_test.py") + reused("a:a_test.py")],
            "8": [listed("a/a_test.py")],
        }
    )
    failed_night(sb)
    (ticket,) = sb.tickets()
    assert verdict_lines(ticket["body"]) == [
        "- `b/b.test.sh`: miss, selected by none of #7, #8"
    ]
    assert "cacheable" not in ticket["body"]
    assert "cache_miss" not in verdict_rows(sb)[0]


def test_a_reused_suite_is_tagged_when_the_selector_listing_was_not_checked(sb):
    red_night(sb)
    sb.set(prs={"7": ["selector: not checked: gone" + reused("b:b.test.sh")]})
    failed_night(sb)
    (line,) = verdict_lines(sb.tickets()[0]["body"])
    assert line.startswith("- `b/b.test.sh`: unknown, "), line
    assert "**cache miss**, reused by #7: drop `b:b.test.sh`" in line, line


def test_a_merge_whose_reuse_was_not_checked_is_named_on_the_ticket(sb):
    red_night(sb)
    sb.set(
        prs={
            "7": [listed("a/a_test.py") + "\n\ncache: not checked: no record"],
            "8": [listed("a/a_test.py")],
        }
    )
    failed_night(sb)
    body = sb.tickets()[0]["body"]
    assert "Cache reuse not checked for #7" in body
    assert "**cache miss**" not in body


def test_a_merge_that_posted_no_comment_is_named_as_reuse_not_checked(sb):
    red_night(sb)
    sb.set(prs={"7": [listed("a/a_test.py")], "8": ["extra run passed: x"]})
    failed_night(sb)
    body = sb.tickets()[0]["body"]
    assert "Cache reuse not checked for #8 (no `selector:` comment)" in body
