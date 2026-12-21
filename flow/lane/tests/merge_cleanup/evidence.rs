//! Tests: `--keep-e2e-artifacts`, and a merged PR head past the local tip.

use super::*;

/// `gh pr update-branch` merges the base into the PR's remote branch, so the
/// merged PR's head is a commit the local branch has never seen. This pushes
/// one commit onto origin's copy of `b` from a second clone and records the
/// new origin head as merged PR 7 into main.
fn move_remote_head(c: &support::cleanup::Cleanup, repo: &std::path::Path, b: &str) {
    let other = c.root().join("updater");
    let (o, origin) = (s(&other), c.root().join("r1.origin.git"));
    c.git_ok(&["clone", "-q", s(&origin), o]);
    c.git_ok(&["-C", o, "checkout", "-q", b]);
    std::fs::write(other.join("g"), "from update-branch\n").unwrap();
    c.git_ok(&["-C", o, "add", "g"]);
    support::identity::fixture_identity_via(&support::cleanup::output, &other, c.tmp.path());
    c.git_ok(&["-C", o, "commit", "-qm", "update branch"]);
    c.git_ok(&["-C", o, "push", "-q", "origin", b]);
    let head = c.rev(&other, "HEAD");
    std::fs::write(c.pr_heads().join(b.replace('/', "__")), format!("7 {head} main")).unwrap();
    assert_ne!(c.rev(repo, b), head);
}

#[test]
fn a_local_tip_that_is_an_ancestor_of_the_merged_prs_head_counts_as_merged() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    move_remote_head(&c, &r, "caneff/open-one");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(run.ok && !run.has("--force"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/open-one"));
    assert!(!c.has_branch(&c.root().join("r1.origin.git"), "caneff/open-one"), "remote branch survived");
}

#[test]
fn a_local_tip_with_a_commit_the_merged_prs_head_lacks_is_still_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    move_remote_head(&c, &r, "caneff/open-one");
    c.git_ok(&["-C", s(&r), "checkout", "-q", "caneff/open-one"]);
    std::fs::write(r.join("h"), "local only\n").unwrap();
    c.git_ok(&["-C", s(&r), "add", "h"]);
    c.git_ok(&["-C", s(&r), "commit", "-qm", "unpushed"]);
    c.git_ok(&["-C", s(&r), "checkout", "-q", "main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/open-one"));
}

fn evidence_workspace(c: &Cleanup, rel: &str) -> (std::path::PathBuf, std::path::PathBuf, std::path::PathBuf) {
    let (r, wt) = lane_workspace(c, rel, "implement-2141");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\nbuild/\n").unwrap();
    std::fs::create_dir_all(wt.join("e2e-artifacts/shots")).unwrap();
    std::fs::write(wt.join("e2e-artifacts/a.png"), "a\n").unwrap();
    std::fs::write(wt.join("e2e-artifacts/shots/b.png"), "b\n").unwrap();
    let kept = r.join("e2e-artifacts/implement-2141-worktree");
    (r, wt, kept)
}

const KEEP: &str = "--keep-e2e-artifacts";

#[test]
fn keep_moves_e2e_evidence_into_the_primary_checkout_and_removes_the_worktree() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "a\n", "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("shots/b.png")).unwrap(), "b\n", "{}", run.text());
    assert!(run.has("kept 2 ignored file(s)"), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn without_the_flag_the_same_workspace_still_refuses_and_keeps_nothing() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41b");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("2 ignored file(s) would be lost"), "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn a_dry_run_names_the_move_leaves_the_files_and_lists_no_blocker_for_them() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41c");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP, "--dry-run"], &[]);
    assert!(run.ok && run.has("would keep 2 ignored file(s)"), "{}", run.text());
    assert_eq!(blocker_lines(&run), vec!["blockers: none".to_string()], "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_refuses_rather_than_overwrite_a_file_already_kept() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41d");
    std::fs::create_dir_all(&kept).unwrap();
    std::fs::write(kept.join("a.png"), "older\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("already exists; nothing was moved"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "older\n");
    assert!(wt.join("e2e-artifacts/a.png").is_file() && wt.join("e2e-artifacts/shots/b.png").is_file(), "{}", run.text());
}

#[test]
fn keep_moves_nothing_while_an_untracked_file_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41e");
    std::fs::write(wt.join("untracked.txt"), "work\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("1 untracked"), "{}", run.text());
    assert!(wt.join("untracked.txt").is_file() && wt.join("e2e-artifacts/a.png").is_file(), "{}", run.text());
    assert!(!r.join("e2e-artifacts").exists(), "evidence moved out of a worktree that was kept: {}", run.text());
}

#[test]
fn keep_with_discard_keeps_the_evidence_and_discards_the_rest() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41g");
    std::fs::write(wt.join("untracked.txt"), "work\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP, "--discard"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(kept.join("a.png").is_file() && kept.join("shots/b.png").is_file(), "evidence was discarded: {}", run.text());
    assert!(!wt.exists(), "{}", run.text());
}

#[test]
fn keep_leaves_an_ignored_file_outside_e2e_artifacts_refusing() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41h");
    std::fs::create_dir_all(wt.join("build")).unwrap();
    std::fs::write(wt.join("build/out.so"), "x\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("1 ignored file(s) would be lost: build/out.so"), "{}", run.text());
    assert!(wt.join("build/out.so").is_file() && wt.join("e2e-artifacts/a.png").is_file(), "{}", run.text());
    assert!(!r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_moves_nothing_when_a_file_appearing_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41i");
    let late = format!("echo late > '{}'", wt.join("late.txt").display());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(wt.join("late.txt").is_file(), "the failpoint did not run: {}", run.text());
    assert!(!run.ok && run.stderr.contains("appeared after the guards passed"), "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_keeps_a_file_that_appears_at_a_kept_path_after_the_guards() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41j");
    let late = format!("echo late > '{}'", wt.join("e2e-artifacts/a.png").display());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "late\n", "the late write was lost: {}", run.text());
}

#[test]
fn keep_takes_one_branch_not_a_sweep_or_a_reap() {
    let c = Cleanup::new();
    let r = c.mkfixture("r41f");
    for mode in ["--sweep", "--reap"] {
        let run = c.mc(Tools::Full, &["--repo", s(&r), mode, KEEP], &[]);
        assert!(!run.ok && run.stderr.contains(&format!("{KEEP} takes one branch, not {mode}")), "{}", run.text());
    }
}

#[test]
fn a_branch_still_at_its_fork_point_is_not_merged_by_a_prs_head_that_contains_it() {
    // A fresh branch is an ancestor of every commit past it; the ancestor
    // case of a merged PR's head must not read that as a landing.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    c.git_ok(&["-C", s(&r), "branch", "caneff/fresh", "main"]);
    let head = c.rev(&r, "origin/main");
    std::fs::write(c.pr_heads().join("caneff__fresh"), format!("7 {head} main")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/fresh"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/fresh"));
}

#[test]
fn a_failed_worktree_removal_stops_before_any_branch_record_or_delete() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41g");
    // Locked after the guards passed, so `worktree remove --force` refuses.
    let late = format!("git -C '{}' worktree lock '{}'", s(&r), s(&wt));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(!run.ok && run.stderr.contains("could not remove the worktree"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let refs = c.git(&["-C", s(&r), "for-each-ref", "refs/deleted"]);
    assert!(String::from_utf8_lossy(&refs.stdout).trim().is_empty(), "a deleted-ref record was written: {}", run.text());
}
