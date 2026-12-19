//! Tests: declared discardable paths and nested worktrees.

use super::*;

/// The repo declares `line` in its AGENTS.md, and git ignores `out/`,
/// `*.egg-info/`, `.scratch/` and `keep.log` (it overwrites `.git/info/exclude`),
/// the shape a repo like sudokumaker-custom-constraints writes in prose today.
fn declare_discardable_and_ignore(r: &std::path::Path, line: &str) {
    std::fs::write(r.join("AGENTS.md"), format!("## Notes\n\n{line}\n")).unwrap();
    std::fs::write(r.join(".git/info/exclude"), "out/\n*.egg-info/\n.scratch/\nkeep.log\n").unwrap();
}

/// A second repo at `other` with its own identity and one commit, whose
/// worktrees a test nests inside a workspace of the first.
fn init_other_repo(c: &Cleanup, other: &std::path::Path) {
    c.git_ok(&["init", "-q", "-b", "main", s(other)]);
    support::identity::fixture_identity_via(&support::cleanup::output, other, c.tmp.path());
    c.git_ok(&["-C", s(other), "commit", "-q", "--allow-empty", "-m", "base"]);
}

#[test]
fn ignored_paths_the_repo_declares_discardable_are_removed_without_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326a", "implement-1326a");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`, `*.egg-info`");
    std::fs::create_dir_all(wt.join("out/deep")).unwrap();
    std::fs::write(wt.join("out/deep/a.bin"), "x\n").unwrap();
    std::fs::create_dir_all(wt.join("pkg.egg-info")).unwrap();
    std::fs::write(wt.join("pkg.egg-info/PKG-INFO"), "x\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has("discarding 2 declared-discardable file(s)"), "{}", run.text());
}

#[test]
fn an_ignored_file_outside_the_declared_list_still_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326b", "implement-1326b");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    std::fs::create_dir_all(wt.join("out")).unwrap();
    std::fs::write(wt.join("out/a.bin"), "x\n").unwrap();
    std::fs::write(wt.join("keep.log"), "evidence\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: keep.log (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join("out/a.bin").is_file(), "{}", run.text());
}

#[test]
fn a_declaration_naming_git_or_scratch_discards_nothing_extra() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r1326c", "implement-1326c");
    declare_discardable_and_ignore(&r, "**Discardable**: `.scratch/`, `*`, `.git`");
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
    std::fs::write(wt.join("keep.log"), "kept\n").unwrap();
    // Unlanded, so scratch has no landing to go under; `*` must not take keep.log either.
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains(".scratch/evidence.log") && run.stderr.contains("keep.log"), "{}", run.text());
    assert!(wt.join(".scratch/evidence.log").is_file() && wt.join("keep.log").is_file(), "{}", run.text());
}

fn registered_names(c: &Cleanup, repo: &std::path::Path) -> String {
    c.git_out(&["-C", s(repo), "worktree", "list", "--porcelain"])
}

#[test]
fn a_clean_registered_worktree_nested_in_scratch_is_removed_with_its_parent() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326d", "implement-1326d");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    // The line, not the registration: the run's later `worktree prune` clears
    // a same-repo registration whether or not the nested removal ran.
    assert!(run.has(&format!("removing the nested worktree at {}", nested.display())), "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_clean_worktree_of_another_repo_nested_in_a_workspace_is_removed_too() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326e", "implement-1326e");
    std::fs::write(r.join(".git/info/exclude"), ".claude/worktrees/\n").unwrap();
    // Not `mkfixture`: it rewrites the shared fake-gh PR-head record for
    // `caneff/merged-one`, so the run reads "not merged" whenever the two
    // tips differ (they differ only when a second boundary ticks over).
    let other = c.root().join("r1326e-other");
    init_other_repo(&c, &other);
    let nested = wt.join(".claude/worktrees/qqrr");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("qqrr"), "{}", registered_names(&c, &other));
}

#[test]
fn a_nested_worktree_holding_uncommitted_work_refuses_until_discard() {
    // Outside `.scratch/`, so a landing does not discard it unasked.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326f", "implement-1326f");
    let nested = wt.join("timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    std::fs::write(nested.join("result.txt"), "3.2s\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("timing/result.txt"), "{}", run.text());
    assert!(nested.join("result.txt").is_file() && wt.exists(), "{}", run.text());

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_nested_worktree_in_scratch_with_uncommitted_work_is_discarded_and_named_when_landed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326l", "implement-1326l");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    std::fs::write(nested.join("result.txt"), "3.2s\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    let listed: Vec<&str> = run.stdout.lines().filter(|l| l.starts_with("  .scratch/")).collect();
    assert_eq!(listed, vec!["  .scratch/timing/"], "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_dry_run_reports_no_blocker_for_a_clean_nested_worktree() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326g", "implement-1326g");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    c.worktree_add(&r, &["--detach", s(&wt.join(".scratch/timing")), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert_eq!(blocker_lines(&run), vec!["blockers: none".to_string()], "{}", run.text());
    assert!(wt.join(".scratch/timing").is_dir(), "{}", run.text());
}

#[test]
fn a_glob_declaration_cannot_reach_scratch() {
    for decl in [".*", ".scr*", "*h"] {
        let c = Cleanup::new();
        let (r, wt) = unlanded_workspace(&c, "r1326h", "implement-1326h");
        declare_discardable_and_ignore(&r, &format!("**Discardable**: `{decl}`"));
        std::fs::create_dir_all(wt.join(".scratch")).unwrap();
        std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
        let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
        assert!(!run.ok && wt.join(".scratch/evidence.log").is_file(), "{decl}: {}", run.text());
    }
}

#[test]
fn a_declared_name_does_not_discard_beneath_scratch() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r1326i", "implement-1326i");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    // Only `out/` is ignored, so git lists `.scratch/out/` itself.
    std::fs::write(r.join(".git/info/exclude"), "out/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch/out")).unwrap();
    std::fs::write(wt.join(".scratch/out/evidence.log"), "kept\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && wt.join(".scratch/out/evidence.log").is_file(), "{}", run.text());
}

#[test]
fn a_copied_worktree_is_files_not_a_nested_worktree() {
    // A byte copy of a worktree keeps its `.git` pointer but is registered
    // nowhere: removing it as a worktree fails, so it must stay plain files.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326j", "implement-1326j");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let real = c.root().join("r1326j-real");
    c.worktree_add(&r, &["--detach", s(&real), "origin/main"]);
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    let copy = wt.join(".scratch/copy");
    assert!(support::cleanup::output(std::process::Command::new("cp").args(["-a", s(&real), s(&copy)])).unwrap().status.success());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    let listed: Vec<&str> = run.stdout.lines().filter(|l| l.starts_with("  .scratch/")).collect();
    assert_eq!(listed, vec!["  .scratch/copy/"], "{}", run.text());
}

#[test]
fn a_locked_nested_worktree_refuses_until_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326k", "implement-1326k");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    c.git_ok(&["-C", s(&r), "worktree", "lock", s(&nested)]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("could not remove the nested worktree"), "{}", run.text());
    assert!(wt.is_dir() && nested.is_dir(), "{}", run.text());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn a_worktree_of_another_repo_under_a_declared_path_is_removed_and_unregistered() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326l", "implement-1326l");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    let other = c.root().join("r1326l-other");
    init_other_repo(&c, &other);
    let nested = wt.join("out/qqrr");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    std::fs::write(nested.join("notes.txt"), "unsaved\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("out/qqrr/notes.txt") && nested.is_dir(), "{}", run.text());
    std::fs::remove_file(nested.join("notes.txt")).unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("qqrr"), "{}", registered_names(&c, &other));
}

#[test]
fn a_clean_nested_worktree_in_an_untracked_directory_is_removed_with_its_parent() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326m", "implement-1326m");
    let other = c.root().join("r1326m-other");
    init_other_repo(&c, &other);
    let nested = wt.join("timing");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("timing"), "{}", registered_names(&c, &other));
}
