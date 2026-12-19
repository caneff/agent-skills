//! Tests: clearing the worker record of a removed worktree.

use super::*;

#[test]
fn without_herdr_the_linked_worktree_is_removed_and_the_skip_reported() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5");
    let wt = c.root().join("r5-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !c.has_branch(&r, "caneff/merged-one") && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("removing the linked worktree at {}", wt.display())), "{}", run.text());
    assert!(run.has("skipped the herdr agent check (herdr is not on PATH)"), "{}", run.text());
    assert!(run.has("skipped the herdr workspace close (herdr is not on PATH)"), "{}", run.text());
}

fn worker_record(workspace: &std::path::Path, branch: &str) -> lane::workers::WorkerRecord {
    lane::workers::WorkerRecord {
        agent: "a".into(),
        tickets: vec!["1".into()],
        branch: branch.into(),
        workspace: workspace.display().to_string(),
        repo: "caneff/r5b".into(),
        cleanup: "cd x && merge-cleanup y --repo x".into(),
        chris_merges: false,
        dispatched_at: "".into(),
        proc_start: "1234567".into(),
    }
}

#[test]
fn a_removed_worktree_clears_its_worker_record_and_leaves_an_unrelated_one() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5b");
    let wt = c.root().join("r5b-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);

    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();
    let elsewhere = c.root().join("elsewhere-wt");
    lane::workers::append(&c.home(), "222", &worker_record(&elsewhere, "caneff/other")).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("cleared the controller's worker record for {}", wt.display())), "{}", run.text());
    assert!(lane::workers::read(&c.home(), "111").is_empty(), "the removed workspace's record should be gone");
    assert_eq!(lane::workers::read(&c.home(), "222").len(), 1, "an unrelated controller's record must survive");
}

/// The kill-mid-rewrite witness must cover `remove_workspace` too, not only
/// controller-adopt's removal: it publishes the same sidecar, so a death
/// halfway through its rewrite must leave that sidecar in its old or its new
/// version, the controller's other worker still readable.
#[test]
fn a_merge_cleanup_killed_mid_rewrite_of_the_sidecar_loses_none_of_its_other_records() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5b");
    let wt = c.root().join("r5b-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let ours = worker_record(&wt, "caneff/merged-one");
    let other = worker_record(&c.root().join("elsewhere-wt"), "caneff/other");
    lane::workers::append(&c.home(), "111", &ours).unwrap();
    lane::workers::append(&c.home(), "111", &other).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[("LANE_SIDECAR_ABORT_MID_WRITE", "111.workers.jsonl")]);
    assert!(!run.ok, "merge-cleanup must die at the failpoint: {}", run.text());
    assert!(!run.has("cleared the controller's worker record"), "it died after the rewrite, not in it: {}", run.text());
    // The half-written temp file is what only a death inside publish leaves;
    // an exit before the rewrite, or after it, leaves none.
    let sessions = c.home().join(".claude/sessions");
    let temps: Vec<_> = std::fs::read_dir(&sessions).unwrap().filter_map(Result::ok).filter(|e| e.file_name().to_string_lossy().ends_with(".tmp")).collect();
    assert_eq!(temps.len(), 1, "expected the failpoint's half-written temp file in {sessions:?}");
    let left = lane::workers::read(&c.home(), "111");
    assert!(left == vec![ours, other.clone()] || left == vec![other], "the sidecar is its old or its new version: {left:?}");
}

/// #1087: `implement-dispatch` records the canonical spelling of a workspace,
/// so `merge-cleanup` must canonicalize the spelling `git worktree list`
/// gives it before matching. Current git already prints the resolved path,
/// so this test puts a `git` on PATH that prints the worktree through a
/// symlink instead, as an older git or an unresolved `.git/worktrees` entry
/// would; only a merge-cleanup that calls the helper still finds the record.
#[test]
fn a_worktree_listed_through_a_symlink_still_clears_its_canonically_spelled_record() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5d");
    let wt = c.root().join("r5d-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let link = c.root().join("r5d-wt-link");
    std::os::unix::fs::symlink(&wt, &link).unwrap();
    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();

    replace_git_with(
        &c,
        "noherdr",
        format!(
            "#!/bin/bash\nfrom='{from}'\nto='{to}'\nif [[ \"$*\" == *\"worktree list\"* ]]; then\n  \"{real}\" \"$@\" | while IFS= read -r l; do echo \"${{l//\"$from\"/\"$to\"}}\"; done\nelse\n  exec \"{real}\" \"$@\"\nfi\n",
            real = which("git").display(),
            from = wt.display(),
            to = link.display(),
        ),
    );

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(lane::workers::read(&c.home(), "111").is_empty(), "the record should be cleared: {}", run.text());
}

#[test]
fn a_dry_run_removal_leaves_the_worker_record_in_place() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5c");
    let wt = c.root().join("r5c-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.exists(), "{}", run.text());
    assert!(!run.has("cleared the controller's worker record"), "{}", run.text());
    assert_eq!(lane::workers::read(&c.home(), "111").len(), 1, "a dry run must not touch the record");
}
