//! Tests: worktrees holding work, and `.scratch/` before and after landing.

use super::*;

#[test]
fn a_worktree_with_a_modified_or_untracked_file_is_refused_naming_it() {
    // An idle herdr agent sits in the worktree: the refusal comes before the
    // live-session guard would close its pane. `status.showUntrackedFiles=no`
    // hides untracked files from a bare `git status`, but not from the guard.
    for (kind, name, hide_untracked) in [("modified", "f", false), ("untracked", "notes", false), ("untracked", "notes", true)] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r23", "implement-23");
        if hide_untracked {
            c.git_ok(&["-C", s(&r), "config", "status.showUntrackedFiles", "no"]);
        }
        dirty(&wt, kind);
        c.set_agents(&format!(r#"[{{"name":"skills-23","pane_id":"w23:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
        c.clear_calls();
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        let want = format!("merge-cleanup: refusing to remove {} — 1 {kind} file(s) would be lost: {name} (--discard overrides)", wt.display());
        assert!(!run.ok && run.stderr.contains(&want), "{kind} {hide_untracked}: {}", run.text());
        assert!(wt.join(name).is_file() && c.has_branch(&r, "caneff/merged-one"), "{kind}: {}", run.text());
        assert!(!c.calls().contains("pane close"), "{kind}: {}", c.calls());
    }
}

#[test]
fn a_worktree_git_cannot_read_is_never_removed() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let wt = other.join(".claude/worktrees/implement-9");
    // A corrupt index: `git status` fails, `git worktree remove --force` would not.
    std::fs::write(other.join(".git/worktrees/implement-9/index"), "junk\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&other), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — git status failed there", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(run.has("  other caneff/merged-one  0 commits past PR #7  worktree: git status failed (unreadable, not removed)"), "{}", run.text());
    assert!(run.has("  other  caneff/merged-one  unreadable, not removed  0 commits past PR #7"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&other, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn force_alone_still_refuses_a_dirty_worktree_and_discard_removes_it() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r24", "implement-24");
    dirty(&wt, "modified");
    dirty(&wt, "untracked");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains("1 modified, 1 untracked file(s) would be lost: f, notes"), "{}", run.text());
    assert!(wt.join("notes").is_file() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("--discard: {} — 1 modified, 1 untracked file(s) would be lost: f, notes", wt.display())), "{}", run.text());
}

#[test]
fn an_unlanded_worktree_holding_scratch_is_refused_naming_it() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r26", "implement-26");
    ignored_dirs(&r, &wt, &[".scratch", "node_modules"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: .scratch/x (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && c.has_branch(&r, "caneff/open-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force", "--dry-run"], &[]);
    assert!(!run.ok && run.stderr.contains(&want) && !run.has("would remove"), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && c.has_branch(&r, "caneff/open-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force", "--discard"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/open-one"), "{}", run.text());
    assert!(run.has(&format!("--discard: {} — 1 ignored file(s) would be lost: .scratch/x", wt.display())), "{}", run.text());
}

#[test]
fn a_landed_branchs_scratch_is_discarded_without_discard_and_each_file_listed() {
    // #1699: scratch is evidence only until the branch lands; after that
    // everything worth keeping is in the review cache.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r26c", "implement-26");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch/sub")).unwrap();
    std::fs::write(wt.join(".scratch/a.log"), "x\n").unwrap();
    std::fs::write(wt.join(".scratch/sub/b.log"), "x\n").unwrap();

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.join(".scratch/a.log").is_file(), "{}", run.text());
    assert!(run.has(&format!("would discard 2 scratch file(s) in {}:", wt.display())), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("discarded 2 scratch file(s) in {}:", wt.display())), "{}", run.text());
    assert!(run.has("  .scratch/a.log") && run.has("  .scratch/sub/b.log"), "{}", run.text());
    assert!(!run.stderr.contains("refusing"), "{}", run.text());
}

#[test]
fn an_unlanded_branchs_scratch_still_blocks_and_force_does_not_discard_it() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r26d", "implement-27");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/a.log"), "x\n").unwrap();

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert!(blocker_lines(&run).contains(&"blocker: scratch 1 file(s): .scratch/a.log".to_string()), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains("1 ignored file(s) would be lost: .scratch/a.log"), "{}", run.text());
    assert!(wt.join(".scratch/a.log").is_file(), "{}", run.text());
}

#[test]
fn a_landed_branch_with_scratch_and_another_ignored_file_still_refuses_without_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r26e", "implement-26");
    ignored_dirs(&r, &wt, &[".scratch", "build"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: build/x", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && wt.join("build/x").is_file(), "{}", run.text());
}
