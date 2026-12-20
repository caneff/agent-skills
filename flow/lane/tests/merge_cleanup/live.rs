//! Tests: a stale-sibling report that names what is left.

use super::*;

/// The siblings: an idle leftover, one with work ahead of main, one with a
/// worker the run file shows live, one dirty, one holding only ignored files,
/// and a folder git no longer tracks.
fn with_siblings(c: &Cleanup, r: &std::path::Path) -> std::path::PathBuf {
    let wts = r.join(".claude/worktrees");
    c.worktree_add(r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    c.worktree_add(r, &["-b", "ahead", s(&wts.join("agent-ahead")), "origin/main"]);
    std::fs::write(wts.join("agent-ahead/f"), "one\nahead\n").unwrap();
    c.git_ok(&["-C", s(&wts.join("agent-ahead")), "commit", "-qam", "ahead"]);
    c.worktree_add(r, &["--detach", s(&wts.join("agent-live")), "origin/main"]);
    c.worktree_add(r, &["--detach", s(&wts.join("agent-dirty")), "origin/main"]);
    std::fs::write(wts.join("agent-dirty/notes"), "unsaved\n").unwrap();
    std::fs::write(r.join(".git/info/exclude"), "scratch/\n").unwrap();
    c.worktree_add(r, &["--detach", s(&wts.join("agent-ignored")), "origin/main"]);
    std::fs::create_dir(wts.join("agent-ignored/scratch")).unwrap();
    std::fs::write(wts.join("agent-ignored/scratch/log"), "evidence\n").unwrap();
    c.live_worker(r, &wts.join("agent-live"), 10);
    std::fs::create_dir(wts.join("agent-orphan")).unwrap();
    std::fs::write(wts.join("agent-orphan/f"), "leftover\n").unwrap();
    wts
}

#[test]
fn stale_siblings_are_listed_and_a_live_worker_is_not() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    let wts = with_siblings(&c, &r);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    assert!(run.line_of("stale, not removed").is_some(), "no stale report: {}", run.text());

    let want = vec![wts.join("agent-old").display().to_string(), format!("{} (not a git worktree)", wts.join("agent-orphan").display())];
    assert_eq!(run.stale(), want, "{}", run.text());
    for d in ["agent-old", "agent-ahead", "agent-live", "agent-orphan"] {
        assert!(wts.join(d).is_dir(), "{d} was removed");
    }
}
