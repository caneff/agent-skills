//! Tests: the claims of every ticket a merged PR closes.

use super::*;

#[test]
fn every_ticket_the_merged_pr_closes_has_its_claim_cleared() {
    // A clump lands as one PR closing several tickets. Every one is cleared,
    // not only the branch's own ticket; otherwise the rest keep a stale
    // in-progress label and assignee that someone clears by hand.
    let c = Cleanup::new();
    let r = c.mkfixture("r20");
    c.mk_implement_branch(&r, "60");
    c.record_pr_closes("7", &["60", "61", "62"]);
    let closed = ("CLOSED\tin-progress\tcaneff", "");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-60"],
        &[("GH_ISSUE_60", closed.0), ("GH_ISSUE_61", closed.0), ("GH_ISSUE_62", closed.0), ("GH_STATE", closed.1)],
    );
    assert!(run.ok, "{}", run.text());
    for n in ["60", "61", "62"] {
        assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "#{n} was not cleared: {}", c.calls());
        assert!(run.has(&format!("clearing #{n}'s in-progress label and assignee")), "{}", run.text());
    }
    assert!(run.has("cleared #60, #61, #62"), "{}", run.text());
}

#[test]
fn a_clump_with_mixed_width_ticket_numbers_sorts_shorter_before_longer() {
    // #983: the comment on the sort claims length-then-text is why the keys
    // are digit strings, but no fixture had mixed widths to prove it. "10"
    // sorts before "9" lexicographically; a plain `tickets.sort()` would
    // report "cleared #10, #9" here. Named for what the sort actually does
    // (shorter before longer, then lexicographic within a width) rather than
    // "ascending numeric order", which it only equals for digit strings
    // without leading zeros.
    let c = Cleanup::new();
    let r = c.mkfixture("r20c");
    c.mk_implement_branch(&r, "9");
    c.record_pr_closes("7", &["9", "10"]);
    let closed = ("CLOSED\tin-progress\tcaneff", "");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-9"],
        &[("GH_ISSUE_9", closed.0), ("GH_ISSUE_10", closed.0), ("GH_STATE", closed.1)],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("cleared #9, #10"), "{}", run.text());
}

#[test]
fn a_branch_number_too_long_for_a_u64_still_has_its_claim_cleared() {
    // #903: the ticket set is digit strings, not parsed numbers, because
    // merge-cleanup reads an existing branch name and must not drop it.
    // 23 digits: past u64::MAX (20 digits, 18446744073709551615).
    let n = "12345678901234567890123";
    let c = Cleanup::new();
    let r = c.mkfixture("r20b");
    c.mk_implement_branch(&r, n);
    let key = format!("GH_ISSUE_{n}");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), &format!("implement-{n}")],
        &[(key.as_str(), "CLOSED\tin-progress\tcaneff"), ("GH_STATE", "")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has(&format!("clearing #{n}'s in-progress label and assignee")), "{}", run.text());
    assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "{}", c.calls());
}

#[test]
fn a_clump_ticket_in_another_repo_is_never_edited() {
    // closingIssuesReferences can name an issue in another repo, and every
    // edit here goes out with this repo's --repo: editing that number here
    // would hit an unrelated issue that happens to share it.
    let c = Cleanup::new();
    let r = c.mkfixture("r21");
    c.mk_implement_branch(&r, "63");
    c.record_pr_closes("7", &["63", "caneff/elsewhere#64"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-63"],
        &[("GH_ISSUE_63", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_64", "CLOSED\tin-progress\tcaneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 63 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 64"), "{}", c.calls());
    // Named, not silently dropped: a claim this run leaves alone has to say so.
    assert!(run.has("skipped clearing caneff/elsewhere#64 (another repo"), "{}", run.text());
}

#[test]
fn a_clump_ticket_still_open_is_left_alone_while_its_siblings_clear() {
    let c = Cleanup::new();
    let r = c.mkfixture("r22");
    c.mk_implement_branch(&r, "65");
    c.record_pr_closes("7", &["65", "66"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-65"],
        &[("GH_ISSUE_65", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_66", "OPEN\tin-progress\tcaneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 65 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 66"), "{}", c.calls());
}

#[test]
fn one_clump_tickets_failed_edit_fails_the_run_and_names_only_that_ticket() {
    let c = Cleanup::new();
    let r = c.mkfixture("r23");
    c.mk_implement_branch(&r, "67");
    c.record_pr_closes("7", &["67", "68"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-67"],
        &[("GH_ISSUE_67", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_68", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_EDIT_FAIL", "68")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("could not clear #68's in-progress label and assignee"), "{}", run.text());
    assert!(!run.stderr.contains("could not clear #67"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 67 --repo"), "the sibling still clears: {}", c.calls());
}

#[test]
fn a_failed_pr_list_fails_the_run_instead_of_reading_as_a_pr_that_closed_nothing() {
    // The clump's list could not be read, so the run does not get to say it
    // cleared the clump: an empty answer and a failed one must not look the
    // same, or the siblings stay claimed under a success report.
    let c = Cleanup::new();
    let r = c.mkfixture("r25");
    c.mk_implement_branch(&r, "70");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-70"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", "fail")],
    );
    assert!(!run.ok, "a failed lookup must fail the run: {}", run.text());
    assert!(run.stderr.contains("could not read which tickets PR #7 closes (gh pr view failed)"), "{}", run.text());
    assert!(run.stderr.contains("re-run: gh pr view 7 --repo"), "the message names the read to redo: {}", run.text());
    // The branch's own ticket is still known, so it still clears.
    assert!(c.calls().contains("gh issue edit 70 --repo"), "{}", c.calls());
}

#[test]
fn an_unparseable_pr_list_answer_fails_the_run_too() {
    // Worse than a transient: a non-JSON answer is not retried into
    // correctness by anything else in the run.
    let c = Cleanup::new();
    let r = c.mkfixture("r26");
    c.mk_implement_branch(&r, "71");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-71"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", "garbage")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("answered something that is not JSON"), "{}", run.text());
}

#[test]
fn only_the_pr_that_landed_this_tip_decides_the_clump_not_every_pr_the_branch_name_ever_had() {
    // Branch names are reused. Unioning every merged PR on the name strips
    // labels and assignees off issues that belonged to an earlier landing —
    // tickets this run has no business unclaiming.
    let c = Cleanup::new();
    let r = c.mkfixture("r27");
    c.mk_implement_branch(&r, "72");
    // PR 7 is this landing, at the branch tip; PR 8 was an older landing on
    // the same name, at a sha this branch has moved past.
    c.record_pr_heads(&r, "implement-72", &[("8", "main"), ("7", "implement-72")]);
    c.record_pr_closes("7", &["72", "73"]);
    c.record_pr_closes("8", &["80", "81"]);
    let closed = "CLOSED\tin-progress\tcaneff";
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-72"],
        &[("GH_ISSUE_72", closed), ("GH_ISSUE_73", closed), ("GH_ISSUE_80", closed), ("GH_ISSUE_81", closed)],
    );
    assert!(run.ok, "{}", run.text());
    for n in ["72", "73"] {
        assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "this landing's #{n} was not cleared: {}", c.calls());
    }
    for n in ["80", "81"] {
        assert!(!c.calls().contains(&format!("gh issue edit {n}")), "an older landing's #{n} was cleared: {}", c.calls());
    }
}

#[test]
fn a_wrong_shape_pr_answer_fails_the_run_like_an_unparseable_one() {
    // Valid JSON of the wrong shape is the same defect as no JSON at all:
    // read as "closes nothing", it clears the branch ticket, reports success
    // and leaves the clump claimed.
    for (scenario, want) in [("wrong-shape", "no closingIssuesReferences array"), ("no-number", "a closing reference has no issue number")] {
        let c = Cleanup::new();
        let r = c.mkfixture(&format!("r28-{scenario}"));
        c.mk_implement_branch(&r, "74");
        let run = c.mc(
            Tools::Full,
            &["--repo", s(&r), "implement-74"],
            &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", scenario)],
        );
        assert!(!run.ok, "{scenario}: {}", run.text());
        assert!(run.stderr.contains(want), "{scenario}: {}", run.text());
    }
}

#[test]
fn a_pr_that_closes_nothing_still_clears_the_branchs_own_ticket() {
    // A one-ticket PR whose closing reference never registered, and the
    // --force path where no merged PR was read at all: the branch name is
    // still the ticket.
    let c = Cleanup::new();
    let r = c.mkfixture("r24");
    c.mk_implement_branch(&r, "69");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-69"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 69 --repo"), "{}", c.calls());
    assert!(
        !run.stdout.lines().any(|l| l.starts_with("cleared ")),
        "one ticket reports as it always did, with no clump summary line: {}",
        run.text()
    );
}

#[test]
fn an_open_tickets_label_and_assignee_are_left_alone() {
    let c = Cleanup::new();
    let r = c.mkfixture("r6");
    c.mk_implement_branch(&r, "43");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-43"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #43"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 43"), "{}", c.calls());
}

#[test]
fn a_closed_ticket_with_no_in_progress_label_is_left_alone() {
    // Already cleared, or never carried the label: nothing to remove, and
    // nothing for `gh issue edit` to error on over an undefined label.
    let c = Cleanup::new();
    let r = c.mkfixture("r7");
    c.mk_implement_branch(&r, "44");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-44"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "bug")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #44"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 44"), "{}", c.calls());
}

#[test]
fn a_failed_issue_read_is_reported_not_swallowed() {
    // GH_STATE unset is the fake's "no issue" failure, not an open issue —
    // the two must not look the same, or a real gh outage silently leaves the
    // stale claim in place.
    let c = Cleanup::new();
    let r = c.mkfixture("r8");
    c.mk_implement_branch(&r, "45");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-45"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("skipped clearing #45's in-progress label and assignee (gh issue view failed)"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 45"), "{}", c.calls());
}

#[test]
fn a_closed_specs_claim_is_cleared_when_its_integration_branch_is_cleaned_up() {
    // #1814: spec-<p> is the integration branch; its closed spec issue kept
    // `in-progress` after the cleanup deleted the branch.
    let c = Cleanup::new();
    let r = c.mkfixture("r5s");
    c.mk_integration_branch(&r, "1729");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "spec-1729"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "spec,in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #1729's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 1729"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
}

#[test]
fn an_open_specs_claim_survives_its_integration_branch_cleanup() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5o");
    c.mk_integration_branch(&r, "1730");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "spec-1730"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "spec,in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}

#[test]
fn a_spec_prefixed_branch_with_a_non_numeric_suffix_clears_no_claim() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5n");
    c.mk_integration_branch(&r, "1729-rework");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "spec-1729-rework"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #"), "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}

#[test]
fn an_integration_branchs_ticket_is_never_cleared() {
    let c = Cleanup::new();
    let r = c.mkfixture("r9");
    c.mk_implement_branch(&r, "spec-46");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-spec-46"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #"), "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}
