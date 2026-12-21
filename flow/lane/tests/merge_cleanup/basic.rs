//! Tests: dry run, the refusals, the full run, `refs/deleted` and the PR arguments.

use super::*;

#[test]
fn dry_run_leaves_branch_and_head_untouched() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let before = c.rev(&r, "HEAD");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(c.has_branch(&r, "caneff/merged-one"));
    assert_eq!(c.rev(&r, "HEAD"), before);
}

#[test]
fn an_unmerged_branch_is_refused_and_force_cleans_it() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(!run.ok && run.stderr.contains("caneff/open-one is not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/open-one"));

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(run.ok && run.has("--force: skipping the merged check for caneff/open-one"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/open-one"));
}

#[test]
fn a_branch_with_commits_past_its_merged_prs_head_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-then-more"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/merged-then-more"));
}

#[test]
fn the_default_branch_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "main"], &[]);
    assert!(!run.ok && run.stderr.contains("merge-cleanup: refusing to delete the default branch main"), "{}", run.text());
    assert!(c.has_branch(&r, "main"));
}

#[test]
fn a_fast_forward_merge_is_deleted_with_d() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged"], &[]);
    assert!(run.ok && run.has("deleted local branch caneff/ff-merged"), "{}", run.text());
    assert!(!run.has("-D"), "{}", run.text());
}

#[test]
fn the_full_run_deletes_both_branches_and_fast_forwards() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
    let origin = c.root().join("r1.origin.git");
    assert!(!c.has_branch(&origin, "caneff/merged-one"), "remote branch survived");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"), "main not fast-forwarded");
    assert!(run.has("fast-forwarding main in"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--force"], &[]);
    assert!(run.has("skipped the local branch delete (no local caneff/merged-one)"), "{}", run.text());
    assert!(run.has("skipped the remote branch delete (origin has no caneff/merged-one)"), "{}", run.text());
}

#[test]
fn the_deleted_tip_is_recorded_under_refs_deleted_keyed_by_its_short_sha() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let tip = c.rev(&r, "caneff/merged-one");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    let record = format!("refs/deleted/caneff/merged-one@{short}");
    assert_eq!(c.rev(&r, &record), tip);
    let line = format!("recorded the tip of caneff/merged-one at {record} (git branch caneff/merged-one {record} restores it)");
    assert!(run.stdout.contains(&line), "{}", run.text());
}

#[test]
fn nested_branch_names_do_not_collide_under_refs_deleted() {
    // #737: git cannot hold refs/deleted/foo and refs/deleted/foo/bar at once.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    c.git_ok(&["-C", s(&r), "branch", "foo", "caneff/local-only"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "foo", "--force"], &[]);
    assert!(run.ok && !c.has_branch(&r, "foo"), "{}", run.text());
    c.git_ok(&["-C", s(&r), "branch", "foo/bar", "caneff/open-one"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "foo/bar", "--force"], &[]);
    assert!(run.ok && !c.has_branch(&r, "foo/bar"), "{}", run.text());
    let records = deleted_records(&c, &r);
    assert_eq!(records.len(), 2, "{records:?}");
    assert!(records.iter().any(|l| l.starts_with("refs/deleted/foo@") && l.ends_with(&c.rev(&r, "caneff/local-only"))), "{records:?}");
    assert!(records.iter().any(|l| l.starts_with("refs/deleted/foo/bar@") && l.ends_with(&c.rev(&r, "caneff/open-one"))), "{records:?}");
}

#[test]
fn deleting_a_branch_name_twice_keeps_both_tips() {
    // The second delete of a name must not overwrite the first record.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    for tip in ["caneff/local-only", "caneff/open-one"] {
        c.git_ok(&["-C", s(&r), "branch", "again", tip]);
        let run = c.mc(Tools::Full, &["--repo", s(&r), "again", "--force"], &[]);
        assert!(run.ok && !c.has_branch(&r, "again"), "{}", run.text());
    }
    let shas: Vec<String> = deleted_records(&c, &r).iter().map(|l| l.rsplit(' ').next().unwrap().to_string()).collect();
    let mut want = vec![c.rev(&r, "caneff/local-only"), c.rev(&r, "caneff/open-one")];
    let mut got = shas.clone();
    want.sort();
    got.sort();
    assert_eq!(got, want);
}

#[test]
fn a_record_that_cannot_be_written_says_so_and_keeps_the_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", "caneff/local-only"]);
    let lock = r.join(format!(".git/refs/deleted/caneff/local-only@{short}.lock"));
    std::fs::create_dir_all(lock.parent().unwrap()).unwrap();
    std::fs::write(&lock, "").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/local-only", "--force"], &[]);
    let want = format!("merge-cleanup: could not record the tip of caneff/local-only at refs/deleted/caneff/local-only@{short}, so it was not deleted: ");
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/local-only"));
}

#[test]
fn a_branch_git_calls_unmerged_falls_back_to_capital_d() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/local-only", "--force"], &[]);
    assert!(run.ok && run.has("with -D"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/local-only"));
}

#[test]
fn pr_flag_resolves_to_the_head_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--pr", "7"], &[]);
    assert!(run.ok && run.has("PR #7 is caneff/merged-one"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_pr_url_resolves_to_the_head_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r3");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "https://github.com/caneff/agent-skills/pull/7"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_bare_number_is_a_pr_and_a_number_with_letters_is_a_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "8"], &[]);
    assert!(!run.ok && run.stderr.contains("merge-cleanup: could not read PR #8"), "{}", run.text());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "8x"], &[]);
    assert!(!run.ok && run.stderr.contains("8x is not merged"), "{}", run.text());
}

#[test]
fn without_gh_an_ancestor_branch_is_cleaned_and_a_squash_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r4");
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "caneff/ff-merged"], &[]);
    assert!(run.ok && !c.has_branch(&r, "caneff/ff-merged"), "{}", run.text());
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_callers_git_dir_does_not_redirect_the_run() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let decoy = c.root().join("decoy.git");
    c.git_ok(&["init", "-q", "--bare", s(&decoy)]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[("GIT_DIR", s(&decoy))]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("would delete local branch caneff/merged-one"), "{}", run.text());
}
