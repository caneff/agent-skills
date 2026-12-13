//! `--resume`, and a claimed spec.

use super::*;

#[test]
fn spec_mode_on_a_claimed_spec_names_the_in_progress_label_and_the_open_integration_pr_2142() {
    // A spec run that has claimed the spec carries in-progress and no ready
    // label; the refusal must say so, not "not labelled ready-for-agent".
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_pr_status("spec-395", "121 OPEN");
    let pr_status = f.pr_status_dir();
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_PR_STATUS", pr_status.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    let text = out_text(&out);
    assert!(refused(&out, &f.calls(), &repo, "395", "labelled in-progress"), "{text}");
    assert!(text.contains("PR #121"), "{text}");
    assert!(!text.contains("not labelled ready"), "{text}");
}

#[test]
fn a_claimed_spec_with_no_integration_pr_says_so_2142() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let pr_status = f.pr_status_dir();
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_PR_STATUS", pr_status.to_str().unwrap())]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "no open integration PR"), "{}", out_text(&out));
}

#[test]
fn a_plain_in_progress_refusal_looks_up_no_pr_2142() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "labelled in-progress"), "{}", out_text(&out));
    assert!(!f.calls().contains("pr list"), "{}", f.calls());
}

#[test]
fn resume_starts_a_controller_in_the_kept_spec_workspace_and_claims_nothing_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3", "--resume"], &scenario);
    let text = out_text(&out);
    assert!(out.status.success(), "{text}");
    let calls = f.calls();
    assert!(!calls.contains("issue edit"), "a resume claimed or released: {calls}");
    assert!(!calls.contains("worktree add"), "{calls}");
    assert!(calls.contains(&format!("herdr worktree open --cwd {} --path {}", repo.display(), wt.display())), "{calls}");
    let prompt = calls.lines().find(|l| l.starts_with("herdr agent prompt")).expect("no prompt");
    assert!(prompt.contains("/implement-spec 395 --slots 3 --controller \"skills-ctl\" -- Resumed run:"), "{prompt}");
    assert!(prompt.contains("implement-spec/SKILL.md § Open the run"), "{prompt}");
    assert!(text.contains("resumed in its kept workspace"), "{text}");
}

#[test]
fn resume_refuses_a_spec_with_no_kept_workspace_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "no kept workspace to resume"), "{}", out_text(&out));
}

#[test]
fn resume_refuses_a_spec_that_is_not_claimed_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success() && text.contains("not a claimed spec"), "{text}");
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn resume_without_spec_is_refused_2131() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395", "--resume"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "--resume only goes with --spec"), "{}", out_text(&out));
}

#[test]
fn a_resume_whose_brief_stalls_keeps_the_claim_2131() {
    // The spec was claimed by the run being resumed: a failed resume must
    // never remove its in-progress label.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}
