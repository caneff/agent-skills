//! Tests: clearing a closed ticket's claim.

use super::*;

#[test]
fn a_closed_tickets_in_progress_label_and_assignee_are_cleared() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5");
    c.mk_implement_branch(&r, "42");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-42"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #42's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 42"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
}

#[test]
fn every_actual_assignee_is_removed_not_just_the_callers_own_login() {
    // `--remove-assignee @me` clears only the identity running cleanup, so a
    // ticket reassigned to someone else kept its assignee. Read the issue's
    // real assignees and remove those.
    let c = Cleanup::new();
    let r = c.mkfixture("r10");
    c.mk_implement_branch(&r, "47");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-47"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "alice,bob")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("--remove-assignee alice,bob"), "{}", c.calls());
    assert!(!c.calls().contains("@me"), "{}", c.calls());
}

#[test]
fn a_closed_ticket_with_no_assignee_only_removes_the_label() {
    let c = Cleanup::new();
    let r = c.mkfixture("r11");
    c.mk_implement_branch(&r, "48");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-48"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "")]);
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 48 --repo") && c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(!c.calls().contains("--remove-assignee"), "{}", c.calls());
}

#[test]
fn a_failed_edit_exits_non_zero_and_names_the_exact_command_to_re_run() {
    // The edit's result must not be discarded: an API failure after the
    // branch and worktree are already gone would report success with no way
    // to repair the claim later. The caller must see non-zero, with a message
    // distinguishing "git cleanup completed" from "claim clearing failed,
    // re-run this".
    let c = Cleanup::new();
    let r = c.mkfixture("r12");
    c.mk_implement_branch(&r, "49");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-49"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "49")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-49"), "{}", run.text());
    assert!(
        run.stderr.contains("git cleanup completed, but could not clear #49's in-progress label and assignee"),
        "{}",
        run.text()
    );
    assert!(
        run.stderr.contains("re-run: gh issue edit 49 --repo") && run.stderr.contains("--remove-label in-progress --remove-assignee caneff"),
        "{}",
        run.text()
    );
}

#[test]
fn a_failed_claim_clear_still_reports_stale_siblings() {
    // Folding the claim-clear failure into cleanup_branch's own bool would
    // make `ok` mean "either step failed", which silently skips the stale
    // report on a run whose git cleanup fully succeeded.
    let c = Cleanup::new();
    let r = c.mkfixture("r13");
    c.mk_implement_branch(&r, "50");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-50"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "50")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-50"), "{}", run.text());
    assert!(run.stale().contains(&wts.join("agent-old").display().to_string()), "{}", run.text());
}

#[test]
fn a_sweep_row_for_a_claim_clear_failure_says_so_distinctly_and_still_fails_the_run() {
    // The sweep table must not map this case to "FAILED", which reads as "the
    // branch survived" — exactly what the stderr line exists to rule out. A
    // branch git fully cleaned gets its own verdict, not the one used for a
    // branch that is still there.
    let c = Cleanup::new();
    let other = c.mkfixture("src2/other");
    c.mk_implement_branch(&other, "51");
    let root = other.parent().unwrap().to_path_buf();
    let run = c.mc(
        Tools::Full,
        &["--sweep", "--root", s(&root), "--yes"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "51")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&other, "implement-51"), "{}", run.text());
    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.iter().any(|r| r.contains("implement-51") && r.contains("claim not cleared") && !r.contains("FAILED")), "{rows:#?}");
}

#[test]
fn a_denied_remote_delete_is_reported_non_success_but_still_clears_the_claim() {
    // `step()`'s result on `git push origin --delete` must not be discarded:
    // a denied delete (branch protection, a race) would leave the remote
    // branch alive while merge-cleanup still exited 0 and told an operator
    // "git cleanup completed" on a run where it hadn't. The PR merged either
    // way, so the claim still clears.
    let c = Cleanup::new();
    let r = c.mkfixture("r14");
    c.mk_implement_branch(&r, "52");
    let origin = c.root().join("r14.origin.git");
    c.git_ok(&["-C", s(&origin), "config", "receive.denyDeletes", "true"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-52"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(c.has_branch(&origin, "implement-52"), "the denied delete should have left the remote branch");
    assert!(
        run.stderr.contains("could not delete remote branch implement-52; re-run: git")
            && run.stderr.contains("push origin --delete implement-52"),
        "{}",
        run.text()
    );
    assert!(c.calls().contains("gh issue edit 52") && c.calls().contains("--remove-label in-progress"), "{}", c.calls());
}

#[test]
fn a_denied_remote_delete_changes_the_claim_clear_failure_wording() {
    // The claim-clear failure message must not unconditionally say "git
    // cleanup completed": that is false when the remote delete also failed,
    // and an operator reading it would think only the label needed a re-run,
    // missing the branch still on origin.
    let c = Cleanup::new();
    let r = c.mkfixture("r15");
    c.mk_implement_branch(&r, "53");
    let origin = c.root().join("r15.origin.git");
    c.git_ok(&["-C", s(&origin), "config", "receive.denyDeletes", "true"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-53"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "53")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(
        run.stderr.contains(
            "git cleanup did not fully complete (the remote branch delete also failed), but could not clear #53's in-progress label and assignee"
        ),
        "{}",
        run.text()
    );
    assert!(!run.stderr.contains("git cleanup completed, but could not clear #53"), "{}", run.text());
}
