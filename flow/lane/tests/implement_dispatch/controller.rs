//! The controller's name and the worker record.

use super::*;

/// Rewrites the stand-in controller's registry record with a sessionId, so a
/// herdr agent's `agent_session.value` can name it.
fn give_controller_a_session_id(f: &Fixture, id: &str) {
    let pid = std::process::id() as i32;
    let stat = lane::proc_info::read_stat(pid).unwrap();
    std::fs::write(
        f.session_file(),
        format!(r#"{{"pid":{pid},"sessionId":"{id}","procStart":"{}","name":"skills-ctl"}}"#, stat.start),
    )
    .unwrap();
}

fn workers_file(f: &Fixture) -> std::path::PathBuf {
    f.home().join(".claude/sessions").join(format!("{}.workers.jsonl", std::process::id()))
}

#[test]
fn a_derived_controller_that_is_a_named_herdr_agent_is_briefed_by_that_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-ctl"}},{"agent_session":{"value":"sid-other"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "410"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-410 /implement 410 --tier heavy --controller \"skills-dc\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn a_controller_whose_herdr_agent_is_unnamed_keeps_its_session_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"agent":"claude","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "411"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("--controller \"skills-ctl\""), "{}", f.calls());
}

#[test]
fn a_failed_agent_listing_refuses_instead_of_briefing_the_session_name() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "true")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "412"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "412", "herdr agent list"), "{}", out_text(&out));
    assert!(!f.calls().contains("herdr agent prompt"), "{}", f.calls());
}

#[test]
fn a_herdr_agent_name_holding_a_double_quote_is_refused_not_dropped() {
    let f = Fixture::new();
    f.reset_home(true);
    give_controller_a_session_id(&f, "sid-ctl");
    f.set_agents(r#"[{"name":"say \"hi\"","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "413"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "413", "double quote"), "{}", out_text(&out));
}

#[test]
fn a_controller_record_with_no_session_id_refuses_even_when_a_named_agent_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let pid = std::process::id() as i32;
    let stat = lane::proc_info::read_stat(pid).unwrap();
    std::fs::write(
        f.session_file(),
        format!(r#"{{"pid":{pid},"procStart":"{}","name":"skills-ctl"}}"#, stat.start),
    )
    .unwrap();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-ctl"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "414"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "414", "no sessionId"), "{}", out_text(&out));
    assert!(!f.calls().contains("herdr agent prompt"), "{}", f.calls());
}

#[test]
fn a_dispatch_appends_a_worker_record_for_the_controllers_own_session() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-415");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    let r = &records[0];
    assert_eq!(r.agent, "sudokumaker-custom-constrain-415");
    assert_eq!(r.tickets, vec!["415".to_string()]);
    assert_eq!(r.branch, "implement-415");
    assert_eq!(r.workspace, wt.display().to_string());
    assert_eq!(r.repo, "caneff/sudokumaker-custom-constraints");
    assert_eq!(r.cleanup, format!("cd {} && merge-cleanup implement-415 --repo {}", repo.display(), repo.display()));
    assert!(!r.chris_merges);
    assert!(!r.dispatched_at.is_empty(), "dispatched_at should be stamped");
    assert_eq!(r.proc_start, f.own_proc_start(), "#964 fix round 1: the record must carry the controller session's own starttime");
}

/// #1087: the record's `workspace` is `canonical_workspace_path`'s output,
/// not the raw spelling of the path dispatch built. `primary` comes from git
/// and is already real, so the raw spelling differs only when a component
/// below it is a symlink: `.claude` here. Only a dispatch that calls the
/// helper writes the resolved path.
#[test]
fn a_dispatch_through_a_symlinked_claude_dir_records_the_canonical_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let real_claude = repo.parent().unwrap().join("real-claude");
    std::fs::create_dir_all(real_claude.join("worktrees")).unwrap();
    std::os::unix::fs::symlink(&real_claude, repo.join(".claude")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    let raw = repo.join(".claude/worktrees/implement-415");
    let canonical = real_claude.canonicalize().unwrap().join("worktrees/implement-415");
    assert_ne!(raw, canonical, "the raw spelling must differ for this test to mean anything");
    assert_eq!(records[0].workspace, canonical.display().to_string());
}

#[test]
fn a_clumps_worker_record_carries_every_ticket_lowest_first() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "420", "416"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].tickets, vec!["416".to_string(), "420".to_string()]);
    assert_eq!(records[0].branch, "implement-416");
}

#[test]
fn a_ready_for_human_worker_records_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "417"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1);
    assert!(records[0].chris_merges);
}

#[test]
fn two_dispatches_from_one_controller_append_two_records() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    assert!(f.dispatch(&["--repo", repo.to_str().unwrap(), "418"], &default_scenario()).status.success());
    assert!(f.dispatch(&["--repo", repo.to_str().unwrap(), "419"], &default_scenario()).status.success());
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 2, "{records:?}");
    assert_eq!(records[0].branch, "implement-418");
    assert_eq!(records[1].branch, "implement-419");
}

#[test]
fn an_explicit_controller_flag_resolved_only_through_the_herdr_hop_still_gets_a_record() {
    let f = Fixture::new();
    f.reset_home(true);
    // The flag ("skills-dc") is neither the live session's own name
    // ("skills-ctl", from reset_home) nor its sessionId directly — only
    // herdr's agent_session.value ties it back to the live session
    // (sid-test, the fixture's fixed sessionId) that resolve_controller_pid
    // must still find.
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-test"}}]"#);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-dc", "421"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let records = lane::workers::read(&f.home(), &std::process::id().to_string());
    assert_eq!(records.len(), 1, "{records:?}");
    assert_eq!(records[0].branch, "implement-421");
}

#[test]
fn a_controller_that_resolves_to_no_live_session_dispatches_with_no_record_and_no_failure() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Names no live session and no herdr agent: the dispatch still succeeds
    // (the brief only needs a string to print), but nothing can be resolved
    // to a pid, so no record is written and nothing panics over it.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "nobody-home", "422"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!workers_file(&f).exists(), "no controller record file should be created");
}
