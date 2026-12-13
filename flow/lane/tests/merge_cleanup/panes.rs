//! Tests: closing idle panes, and what appears after the guards passed.

use super::*;

#[test]
fn an_idle_herdr_agents_pane_is_closed_and_the_cleanup_proceeds() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r10", "implement-5");
    c.set_agents(&format!(r#"[{{"name":"skills-idle","pane_id":"w7:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    c.set_workspaces_at(&[("w10", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let calls = c.calls();
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(calls.lines().any(|l| l == "herdr pane close w7:p1"), "{calls}");
    assert!(calls.lines().any(|l| l == "herdr workspace close w10"), "{calls}");
    assert!(run.has("closing idle herdr agent skills-idle's pane (w7:p1)"), "{}", run.text());
}

#[test]
fn a_done_herdr_agent_counts_as_idle() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r10", "implement-5");
    c.set_agents(&format!(r#"[{{"name":"skills-done","pane_id":"w7:p2","cwd":"{}/sub","agent_status":"done"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr pane close w7:p2"), "{}", c.calls());
}

#[test]
fn a_working_or_blocked_herdr_agent_refuses() {
    for status in ["working", "blocked"] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r10", "implement-5");
        c.set_agents(&format!(r#"[{{"name":"skills-{status}","pane_id":"w8:p1","cwd":"{}","agent_status":"{status}"}}]"#, wt.display()));
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{status}: {}", run.text());
        assert!(run.stderr.contains(&format!("herdr agent skills-{status} (w8:p1)")), "{}", run.text());
    }
}

#[test]
fn a_working_sibling_refuses_before_an_idle_agents_pane_is_closed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r12", "implement-7");
    c.set_agents(&format!(
        r#"[{{"name":"skills-idle2","pane_id":"w9:p1","cwd":"{w}","agent_status":"idle"}},{{"name":"skills-working2","pane_id":"w9:p2","cwd":"{w}","agent_status":"working"}}]"#,
        w = wt.display()
    ));
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(!c.calls().contains("herdr pane close"), "{}", c.calls());
}

#[test]
fn a_failed_herdr_pane_close_refuses_explicitly() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r13", "implement-8");
    c.set_agents(&format!(r#"[{{"name":"skills-stuck","pane_id":"w11:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("HERDR_PANE_CLOSE_FAIL", "w11:p1")]);
    let want = format!("merge-cleanup: refusing to remove {} — failed to close herdr agent skills-stuck's pane (w11:p1)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_live_registry_pid_with_no_herdr_agent_still_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r11", "implement-6");
    c.session("r11", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.has(&format!("pid {}", me())) && wt.is_dir(), "{}", run.text());
}

/// A registry record whose pid is alive but whose `procStart` doesn't match
/// that pid's own `/proc/<pid>/stat` starttime is a stale record from a dead
/// session whose pid has since been reused, not a live one — the live-session
/// guard must not refuse the removal over it.
#[test]
fn a_registry_pid_alive_but_reused_does_not_block_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r17", "implement-851");
    c.session("r17", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"not-the-real-start"}}"#, me(), wt.display()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_herdr_agent_with_no_name_refuses_whatever_its_status() {
    // An agent herdr cannot name cannot be classified, so it blocks — alone
    // and idle, or working behind a registry session it would explain.
    for (status, registry) in [("idle", false), ("working", true)] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r22", "implement-22");
        if registry {
            c.session("r22", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-22"}}"#, me(), wt.display()));
        }
        c.set_agents(&format!(
            r#"[{{"pane_id":"w22:p1","cwd":"{}","agent_status":"{status}","agent_session":{{"value":"sess-22"}}}}]"#,
            wt.display()
        ));
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        assert!(!run.ok && run.stderr.contains("a live session is in it: an unnamed herdr agent (w22:p1)"), "{status}: {}", run.text());
        assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{status}");
        assert!(!c.calls().contains("pane close"), "{}", c.calls());
    }
}

#[test]
fn a_file_that_appears_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r30", "implement-879a");
    let late = wt.join("late-note");
    let run = mc_with_late(&c, &r, &[], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file() && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — 1 untracked file(s) would be lost: late-note (appeared after the guards passed)",
        wt.display()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn discard_covers_only_what_the_guards_reported_not_a_file_that_appears_after() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r31", "implement-879b");
    std::fs::write(wt.join("reported"), "seen by the guard\n").unwrap();
    let late = wt.join("late-note");
    let run = mc_with_late(&c, &r, &["--discard"], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file() && wt.join("reported").is_file(), "{}", run.text());
    assert!(run.stderr.contains("1 untracked file(s) would be lost: late-note (appeared after the guards passed)"), "{}", run.text());
}

#[test]
fn discard_does_not_cover_a_file_that_appears_inside_a_reported_untracked_directory() {
    // Git collapses an untracked directory to one `dir/` entry, so a file
    // added inside it after the guards read the same as before.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r33", "implement-879d");
    std::fs::create_dir_all(wt.join("evidence")).unwrap();
    std::fs::write(wt.join("evidence/a.log"), "seen by the guard\n").unwrap();
    let late = wt.join("evidence/b.log");
    let run = mc_with_late(&c, &r, &["--discard"], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file(), "{}", run.text());
    assert!(run.stderr.contains("1 untracked file(s) would be lost: evidence/b.log (appeared after the guards passed)"), "{}", run.text());
}

#[test]
fn a_session_whose_idle_pane_the_guard_closed_does_not_refuse_the_recheck() {
    // Once its pane is closed herdr stops listing the agent, but the
    // session's pid can outlive that; the guard already cleared it.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r34", "implement-879e");
    c.session("r34", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-34","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-34","pane_id":"w34:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-34"}}}}]"#,
        wt.display()
    ));
    let agents = c.root().join("agents.json");
    let late = format!(r#"echo '{{"result":{{"agents":[]}}}}' > '{}'"#, agents.display());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(std::fs::read_to_string(&agents).unwrap().contains(r#""agents":[]"#), "the failpoint did not run");
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn an_idle_herdr_agent_that_appears_after_the_guards_refuses_the_removal() {
    // An idle agent explains its own registry session and is no blocker to
    // `live_items`, so one that arrived after `guard_live` passed the recheck
    // with a pane nobody closed.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r35", "implement-879f");
    let staged_agents = c.root().join("staged-agents.json");
    std::fs::write(
        &staged_agents,
        format!(
            r#"{{"result":{{"agents":[{{"name":"skills-late","pane_id":"w35:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-35"}}}}]}}}}"#,
            wt.display()
        ),
    )
    .unwrap();
    let staged_session = c.root().join("staged-session.json");
    std::fs::write(&staged_session, format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-35","procStart":"{}"}}"#, me(), wt.display(), me_start())).unwrap();
    let session = c.home().join(".claude/sessions/late.json");
    let late = format!(
        "cat '{}' > '{}' && cat '{}' > '{}'",
        staged_agents.display(),
        c.root().join("agents.json").display(),
        staged_session.display(),
        session.display()
    );
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(session.is_file(), "the failpoint did not run: {}", run.text());
    assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — a live session is in it: herdr agent skills-late (w35:p1) (appeared after the guards passed)",
        wt.display()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn a_live_session_that_appears_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r32", "implement-879c");
    let staged = c.root().join("staged-session.json");
    std::fs::write(&staged, format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start())).unwrap();
    let dest = c.home().join(".claude/sessions/late.json");
    let run = mc_with_late(&c, &r, &[], &format!("cat '{}' > '{}'", staged.display(), dest.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(dest.is_file() && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — a live session is in it: pid {} (appeared after the guards passed)",
        wt.display(),
        me()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn a_registry_session_matching_an_idle_herdr_agent_has_its_pane_closed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r14", "implement-745a");
    c.session("r14", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-14"}}"#, me(), wt.display()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-14","pane_id":"w12:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-14"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr pane close w12:p1"), "{}", c.calls());
}

#[test]
fn a_registry_session_matching_a_working_herdr_agent_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r15", "implement-745b");
    c.session("r15", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-15"}}"#, me(), wt.display()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-15","pane_id":"w13:p1","cwd":"{}","agent_status":"working","agent_session":{{"value":"sess-15"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("herdr agent skills-15 (w13:p1)") && wt.is_dir(), "{}", run.text());
}

#[test]
fn a_registry_session_with_no_matching_herdr_agent_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r16", "implement-745c");
    c.session("r16", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-16-unmatched","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-16","pane_id":"w14:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-other"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains(&format!("a live session is in it: pid {}", me())) && wt.is_dir(), "{}", run.text());
    assert!(!c.calls().contains("pane close"), "{}", c.calls());
}
