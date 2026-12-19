//! Tests: slices landed on a spec's integration branch.

use super::*;

#[test]
fn a_slice_merged_into_its_integration_branch_is_cleaned_up() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s1", "71");
    let tip = c.rev(&r, "implement-71");
    c.squash_into(&r, "implement-71", "spec-900");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-71"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-71"), "{}", run.text());
    assert!(!c.has_branch(&c.root().join("s1.origin.git"), "implement-71"), "remote branch survived");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);
    assert_eq!(c.rev(&r, &format!("refs/deleted/implement-71@{short}")), tip);
}

#[test]
fn a_slice_merged_nowhere_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s2", "72");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-72"], &[]);
    assert_refused(&c, &r, &wt, "72", &run);
}

#[test]
fn a_lone_ticket_merged_only_into_an_integration_branch_is_refused() {
    // No recorded base: a PR into spec-900 is not this branch's landing,
    // and the refusal says which PR GitHub shows merged, and where.
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s3", "73");
    c.git_ok(&["-C", s(&r), "config", "--unset", "branch.implement-73.base"]);
    c.squash_into(&r, "implement-73", "spec-900");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-73"], &[]);
    assert_refused(&c, &r, &wt, "73", &run);
    assert!(
        run.stderr.contains("PR #7 merged implement-73 into spec-900, which is not main, and implement-73 has no recorded spec base"),
        "{}",
        run.text()
    );
}

#[test]
fn a_slice_merged_into_another_specs_branch_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s4", "74");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "main:spec-901"]);
    c.squash_into(&r, "implement-74", "spec-901");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-74"], &[]);
    assert_refused(&c, &r, &wt, "74", &run);
    assert!(run.stderr.contains("into spec-901, which is neither main nor its recorded base spec-900"), "{}", run.text());
}

#[test]
fn a_recorded_base_that_names_no_integration_branch_is_no_slice() {
    // `spec-<digits>` is the only base dispatch records; any other value is a
    // key set by hand, and a PR into it is not a landing.
    for (n, base) in [("75", "feature-x"), ("79", "spec-x")] {
        let c = Cleanup::new();
        let (r, wt) = slice_workspace(&c, &format!("s5-{n}"), n);
        c.git_ok(&["-C", s(&r), "push", "-q", "origin", &format!("main:{base}")]);
        c.git_ok(&["-C", s(&r), "config", &format!("branch.implement-{n}.base"), base]);
        c.squash_into(&r, &format!("implement-{n}"), base);
        let run = c.mc(Tools::Full, &["--repo", s(&r), &format!("implement-{n}")], &[]);
        assert_refused(&c, &r, &wt, n, &run);
    }
}

#[test]
fn without_gh_a_slice_on_origin_spec_is_cleaned_and_a_lone_ticket_there_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s6", "76");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "implement-76:spec-900"]);
    c.git_ok(&["-C", s(&r), "config", "--unset", "branch.implement-76.base"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-76"], &[]);
    assert_refused(&c, &r, &wt, "76", &run);

    c.git_ok(&["-C", s(&r), "config", "branch.implement-76.base", "spec-900"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-76"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-76"), "{}", run.text());
}

#[test]
fn a_slice_landing_clears_its_open_tickets_claim_and_leaves_it_open() {
    // The integration PR into main closes the slice ticket later; the claim
    // is over now.
    let c = Cleanup::new();
    let (r, _wt) = slice_workspace(&c, "s7", "77");
    c.squash_into(&r, "implement-77", "spec-900");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-77"],
        &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #77's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 77 --repo"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress") && c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
    assert!(!c.calls().contains("issue close") && !c.calls().contains("--state closed"), "{}", c.calls());
}

#[test]
fn a_slice_landing_leaves_another_open_tickets_claim_alone() {
    // Only the slice's own ticket is cleared while open: any other ticket
    // its PR names is still someone's claim until it closes.
    let c = Cleanup::new();
    let (r, _wt) = slice_workspace(&c, "s9", "80");
    c.squash_into(&r, "implement-80", "spec-900");
    c.record_pr_closes("7", &["81"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-80"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 80 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 81"), "{}", c.calls());
}

#[test]
fn a_lone_tickets_open_claim_is_still_left_alone_after_a_main_merge() {
    // The slice rule is the recorded base's, not every implement branch's.
    let c = Cleanup::new();
    let r = c.mkfixture("s8");
    c.mk_implement_branch(&r, "78");
    c.git_ok(&["-C", s(&r), "config", "branch.implement-78.base", "spec-900"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-78"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 78"), "{}", c.calls());
}
