//! Tests: `--unlock-agent`.

use super::*;

/// The reason Claude Code gives the lock on a subagent's isolation worktree.
fn lock_as(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path, reason: &str) {
    c.git_ok(&["-C", s(r), "worktree", "lock", "--reason", reason, s(wt)]);
}

#[test]
fn unlock_agent_unlocks_and_removes_the_worktree_that_agent_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400a", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 2705204 start 1)");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

/// The lock's reason as git lists it, `None` for an unlocked worktree.
fn lock_of(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path) -> Option<String> {
    let listing = c.git_out(&["-C", s(r), "worktree", "list", "--porcelain"]);
    let all = lane::worktree::Worktrees::parse(&listing).unwrap();
    all.all().iter().find(|w| w.path == wt.display().to_string()).unwrap().lock.clone()
}

#[test]
fn unlock_agent_refuses_a_lock_that_does_not_name_that_agent_and_leaves_it() {
    // Another agent, one whose id only starts with the asked one, no agent at
    // all, and a lock with no reason.
    for reason in ["claude agent agent-ffff (pid 7)", "claude agent agent-a8cbf0 (pid 7)", "kept for a8cb", ""] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r2400b", "agent-a8cb");
        if reason.is_empty() {
            c.git_ok(&["-C", s(&r), "worktree", "lock", s(&wt)]);
        } else {
            lock_as(&c, &r, &wt, reason);
        }
        c.set_agents(&format!(r#"[{{"name":"skills-idle","pane_id":"w8:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
        c.clear_calls();
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{reason}: {}", run.text());
        assert!(run.stderr.contains("the lock does not name agent a8cb"), "{reason}: {}", run.text());
        assert_eq!(lock_of(&c, &r, &wt).as_deref(), Some(reason), "{}", run.text());
        assert!(!c.calls().contains("herdr pane close"), "{reason}: {}", c.calls());
    }
}

#[test]
fn without_unlock_agent_an_agents_locked_worktree_is_refused_and_stays_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400c", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 7)");
    for flags in [&[][..], &["--discard"]] {
        let args: Vec<&str> = ["--repo", s(&r), "caneff/merged-one"].iter().chain(flags).copied().collect();
        let run = c.mc(Tools::NoHerdr, &args, &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
        assert_eq!(lock_of(&c, &r, &wt).as_deref(), Some("claude agent agent-a8cb (pid 7)"), "{}", run.text());
    }
}

#[test]
fn unlock_agent_leaves_the_lock_when_another_guard_refuses_or_the_run_is_dry() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400d", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 7)");
    let args = ["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"];
    std::fs::write(wt.join("notes"), "unsaved").unwrap();
    let run = c.mc(Tools::NoHerdr, &args, &[]);
    assert!(!run.ok && run.stderr.contains("untracked"), "{}", run.text());
    assert!(lock_of(&c, &r, &wt).is_some(), "{}", run.text());

    std::fs::remove_file(wt.join("notes")).unwrap();
    let dry = c.mc(Tools::NoHerdr, &[&args[..], &["--dry-run"]].concat(), &[]);
    assert!(dry.ok && wt.is_dir() && lock_of(&c, &r, &wt).is_some(), "{}", dry.text());
    assert!(dry.stdout.contains("would unlocking the worktree at"), "{}", dry.text());
}

#[test]
fn unlock_agent_cleans_up_a_worktree_that_is_not_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400e", "agent-a8cb");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn unlock_agent_wants_an_id_and_the_single_branch_form() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2400f");
    for (args, want) in [
        (&["caneff/merged-one", "--unlock-agent"][..], "--unlock-agent needs an agent id"),
        (&["caneff/merged-one", "--unlock-agent", "--dry-run"], "--unlock-agent needs an agent id"),
        (&["--sweep", "--unlock-agent", "a8cb"], "--unlock-agent takes one branch, not --sweep"),
        (&["--reap", "--unlock-agent", "a8cb"], "--unlock-agent takes one branch, not --reap"),
    ] {
        let args: Vec<&str> = ["--repo", s(&r)].iter().chain(args).copied().collect();
        let run = c.mc(Tools::NoHerdr, &args, &[]);
        assert!(!run.ok && run.stderr.contains(want), "{args:?}: {}", run.text());
    }
    assert!(c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn help_documents_unlock_agent() {
    let c = Cleanup::new();
    let run = c.mc(Tools::NoHerdr, &["--help"], &[]);
    assert!(run.ok && run.stdout.contains("[--unlock-agent <id>]") && run.stdout.contains("claude agent agent-<id>"), "{}", run.text());
}

#[test]
fn a_failure_after_the_removal_still_closes_the_herdr_workspace() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r9", "implement-4");
    std::fs::write(r.join(".git/refs/heads/caneff/merged-one.lock"), "").unwrap();
    c.set_workspaces_at(&[("w6", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && !wt.exists(), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr workspace close w6"), "{}", c.calls());
}

#[test]
fn the_worktree_under_cleanup_is_not_a_stale_sibling() {
    let c = Cleanup::new();
    let r = c.mkfixture("r8");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &[s(&wts.join("implement-3")), "caneff/ff-merged"]);
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(run.stale(), vec![wts.join("agent-old").display().to_string()], "{}", run.text());
}
