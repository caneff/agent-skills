//! Tests: live sessions and herdr agents that refuse a removal.

use super::*;

#[test]
fn a_live_registry_pid_in_the_workspace_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    c.session("live", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — a live session is in it: pid {}", wt.display(), me());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_herdr_agent_in_the_workspace_with_no_status_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    c.set_agents(&format!(r#"[{{"name":"skills-1","pane_id":"w2:p1","cwd":"{}"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("a live session is in it: herdr agent skills-1 (w2:p1)"), "{}", run.text());
    assert!(wt.is_dir());
}

#[test]
fn a_herdr_that_cannot_list_its_agents_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("HERDR_FAIL", "1")]);
    let want = format!("merge-cleanup: refusing to remove {} — herdr agent list failed", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir());
}

/// The siblings: an idle leftover, one with work ahead of main, one with a
/// live session, one dirty, one holding only ignored files, a folder git no
/// longer tracks, plus a live pid and a herdr agent in a path that merely
/// starts with the workspace's, and a crashed session's registry file.
fn with_siblings(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path) -> std::path::PathBuf {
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
    c.session("sibling", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wts.join("agent-live").display(), me_start()));
    c.session("prefix", &format!(r#"{{"pid":{},"cwd":"{}0","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(r#"[{{"name":"skills-10","pane_id":"w3:p1","cwd":"{}0"}}]"#, wt.display()));
    std::fs::create_dir(wts.join("agent-orphan")).unwrap();
    std::fs::write(wts.join("agent-orphan/f"), "leftover\n").unwrap();
    let mut child = spawn(&mut std::process::Command::new("true")).unwrap();
    let dead = child.id();
    child.wait().unwrap();
    c.session("dead", &format!(r#"{{"pid":{dead},"cwd":"{}"}}"#, wt.display()));
    c.set_workspaces_at(&[("w1", r), ("w9", wt)]);
    wts
}

#[test]
fn dry_run_finds_the_herdr_workspace_but_does_not_close_it() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    with_siblings(&c, &r, &wt);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.is_dir(), "{}", run.text());
    assert!(c.calls().contains("herdr workspace list") && !c.calls().contains("workspace close"), "{}", c.calls());
    assert!(run.has("would closing herdr workspace w9: herdr workspace close w9"), "{}", run.text());
}

#[test]
fn a_dead_pid_and_sessions_elsewhere_do_not_block_and_stale_siblings_are_listed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    let wts = with_siblings(&c, &r, &wt);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    let calls = c.calls();
    assert!(calls.lines().any(|l| l == "herdr workspace close w9") && !calls.contains("close w1"), "{calls}");
    let stale_at = run.line_of("stale, not removed").expect("no stale report");
    assert!(run.line_of("closing herdr workspace w9").unwrap() > stale_at, "{}", run.text());

    let want = vec![wts.join("agent-old").display().to_string(), format!("{} (not a git worktree)", wts.join("agent-orphan").display())];
    assert_eq!(run.stale(), want, "{}", run.text());
    for d in ["agent-old", "agent-ahead", "agent-live", "agent-orphan"] {
        assert!(wts.join(d).is_dir(), "{d} was removed");
    }
}

#[test]
fn a_failed_worktree_removal_leaves_the_herdr_workspace_open() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r7", "implement-2");
    c.git_ok(&["-C", s(&r), "worktree", "lock", s(&wt)]);
    c.set_workspaces_at(&[("w5", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && wt.is_dir(), "{}", run.text());
    assert!(!c.calls().contains("workspace close"), "{}", c.calls());
}
