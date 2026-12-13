//! The report's send-to line, the model, the brief and the controller flag.

use super::*;

const AGENT_395: &str = "sudokumaker-custom-constrain-395";

/// A real, live child process — what a real Claude session's pid would be,
/// so the registry file's alive check has something real to check.
fn spawn_live() -> std::process::Child {
    std::process::Command::new("sleep").arg("30").spawn().unwrap()
}

#[test]
fn the_report_names_the_workers_claude_session_beside_the_herdr_agent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    // herdr reports which sessionId it attached to the agent this run just
    // started; the registry file carrying that same sessionId is the
    // worker's, the way merge-cleanup already resolves occupancy.
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-395"}}}}]"#));
    let mut child = spawn_live();
    let proc_start = lane::proc_info::read_stat(child.id() as i32).unwrap().start;
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", child.id())),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"implement-395-42","sessionId":"sess-395","procStart":"{proc_start}"}}"#,
            child.id(),
            wt.display()
        ),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = child.kill();
    let _ = child.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("send to (SendMessage): implement-395-42"), "{}", out_text(&out));
}

#[test]
fn no_matching_herdr_agent_session_reports_not_registered_yet_instead_of_failing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("send to (SendMessage): not registered yet; ListAgents shows it as implement-395-…"), "{}", out_text(&out));
}

#[test]
fn a_non_worker_session_sharing_the_worktree_and_sorting_first_is_not_reported() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-worker"}}}}]"#));
    // Two live sessions share the worktree's cwd: a stray one (someone else
    // attached a session in the same workspace) and the real worker. The
    // stray one's registry file is named to sort first regardless of the
    // two real pids, the way live_in's own file-name order could otherwise
    // pick it — only the herdr-reported sessionId decides which one wins.
    let mut other = spawn_live();
    let mut worker = spawn_live();
    let other_start = lane::proc_info::read_stat(other.id() as i32).unwrap().start;
    let worker_start = lane::proc_info::read_stat(worker.id() as i32).unwrap().start;
    std::fs::write(
        f.home().join(".claude/sessions").join("0000000001.json"),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"not-the-worker","sessionId":"sess-other","procStart":"{other_start}"}}"#,
            other.id(),
            wt.display()
        ),
    )
    .unwrap();
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", worker.id())),
        format!(
            r#"{{"pid":{},"cwd":"{}","name":"implement-395-42","sessionId":"sess-worker","procStart":"{worker_start}"}}"#,
            worker.id(),
            wt.display()
        ),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = other.kill();
    let _ = other.wait();
    let _ = worker.kill();
    let _ = worker.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        out_text(&out).contains("send to (SendMessage): implement-395-42"),
        "the non-worker session sorting first should not be reported: {}",
        out_text(&out)
    );
}

#[test]
fn a_live_matching_session_with_no_name_key_at_all_reports_not_registered_yet() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    f.set_agents(&format!(r#"[{{"name":"{AGENT_395}","agent_session":{{"value":"sess-395"}}}}]"#));
    // A live, sessionId-matching registry file with no "name" key at all —
    // real files sometimes lack it.
    let mut child = spawn_live();
    std::fs::write(
        f.home().join(".claude/sessions").join(format!("{}.json", child.id())),
        format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-395"}}"#, child.id(), wt.display()),
    )
    .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let _ = child.kill();
    let _ = child.wait();
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        out_text(&out).contains("send to (SendMessage): not registered yet; ListAgents shows it as implement-395-…"),
        "a nameless session should report the fallback, not a blank name: {}",
        out_text(&out)
    );
}

#[test]
fn model_reaches_agent_start_and_pane_falls_back_to_pane_list() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_NO_ROOT_PANE", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--model", "opus", "397"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l == format!("herdr agent start sudokumaker-custom-constrain-397 --kind claude --pane w8:p3 -- --model opus --plugin-dir {}", mods(&f))),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_a_model_other_than_sonnet_or_opus() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--model", "haiku", "398"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "398", "model"), "{}", out_text(&out));
}

#[test]
fn a_flag_with_no_value_is_refused_not_looped_on() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["398", "--model"], &default_scenario());
    assert!(!out.status.success());
    assert!(out_text(&out).contains("--model needs a value"), "{}", out_text(&out));
    let _ = repo;
}

#[test]
fn a_documentation_label_puts_tier_light_in_the_brief() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "documentation,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "403"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-403 /implement 403 --tier light --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn controller_flag_overrides_the_session_registry() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "other-9", "404"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-404 /implement 404 --tier heavy --controller \"other-9\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_when_no_controller_session_is_found_and_none_is_named() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::remove_file(f.session_file()).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "405"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "405", "controller"), "{}", out_text(&out));
}

#[test]
fn skips_a_session_file_whose_procstart_is_not_the_live_process() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_session("skills-ctl", "1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "406"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "406", "controller"), "{}", out_text(&out));
}

#[test]
fn a_controller_name_with_spaces_reaches_the_brief_whole_quoted() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_session("bank drill composition", &f.own_proc_start());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "407"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-407 /implement 407 --tier heavy --controller \"bank drill composition\" --wait --until working --timeout 120000"),
        "{}",
        f.calls()
    );
}

#[test]
fn refuses_a_controller_name_holding_a_double_quote() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "say \"hi\"", "408"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "408", "controller"), "{}", out_text(&out));
}

#[test]
fn the_base_is_origin_master_when_origin_has_no_main_and_no_head() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("masteronly", "master");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "401"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-401");
    let wt_head =
        String::from_utf8(std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "rev-parse", "HEAD"]).output().unwrap().stdout).unwrap();
    let origin_master =
        String::from_utf8(std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "rev-parse", "origin/master"]).output().unwrap().stdout)
            .unwrap();
    assert_eq!(wt_head, origin_master);
}

#[test]
fn refuses_when_the_resolved_base_is_not_on_origin() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("trunkonly", "trunk");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "402"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "402", "origin/main"), "{}", out_text(&out));
}
