//! Session, spec-run and worker caps.

use super::*;

/// `spec` spec runs and `workers` implement workers of `repo`, all `working`.
fn sessions_of(repo: &str, spec: usize, workers: usize) -> String {
    let specs = (0..spec).map(|i| format!("{repo}-spec-{}", 900 + i));
    let plain = (0..workers).map(|i| format!("{repo}-{}", 700 + i));
    let rows: Vec<String> = specs.chain(plain).map(|n| format!(r#"{{"name":"{n}","agent_status":"working"}}"#)).collect();
    format!("[{}]", rows.join(","))
}

/// A held slot is a dispatch that passed the count and has no agent yet: its
/// file is locked, as the running dispatch holds it.
fn hold_slot(f: &Fixture, agent: &str) -> std::process::Child {
    let dir = f.home().join(".implement-dispatch-slots");
    std::fs::create_dir_all(&dir).unwrap();
    let holder = std::process::Command::new("flock").arg(dir.join(agent)).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    holder
}

const DECLARED: &str = "# Dispatching workers\n\n- **Dispatch cap** (Chris, 2026-11-08): a controller has at most 2 workers out at once, and at most 1 whose tickets change the\n  same `*.user.js`; a new ticket waits for a slot.\n- **Other**: at most 99 workers.\n";

/// Commits `docs/agents/dispatch.md` on origin/main, the tree dispatch reads.
fn declare_cap(repo: &std::path::Path, text: &str) {
    let git = |a: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(repo).args(a).status().unwrap().success(), "git {a:?}");
    git(&["fetch", "-q", "origin"]);
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::create_dir_all(repo.join("docs/agents")).unwrap();
    std::fs::write(repo.join("docs/agents/dispatch.md"), text).unwrap();
    git(&["add", "docs/agents/dispatch.md"]);
    git(&["commit", "-qm", "cap"]);
    git(&["push", "-q", "origin", "main"]);
}

#[test]
fn a_plain_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 5, 23));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_slice_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    f.set_agents(&sessions_of("other", 5, 23));
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_spec_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 2, 26));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_dispatch_below_the_session_cap_goes_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 5, 22));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn done_agents_and_agents_that_are_no_implement_session_do_not_count() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let agents = r#"[{"name":"other-1","agent_status":"done"},{"name":"other-spec-2","agent_status":"done"},{"name":"skills-ctl","agent_status":"working"},{"agent":"claude","agent_status":"working"},{"name":"other-3","agent_status":"idle"}]"#;
    f.set_agents(agents);
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "2")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_session_cap_that_is_not_a_number_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "lots")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "IMPLEMENT_SESSION_CAP"), "{}", out_text(&out));
}

#[test]
fn an_agent_listing_that_fails_refuses_a_plain_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-ctl", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "live implement sessions cannot be counted"), "{}", out_text(&out));
}

#[test]
fn a_dispatch_still_starting_counts_against_the_session_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 0, 1));
    let mut holder = hold_slot(&f, "elsewhere-12");
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "2")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(refused(&out, &f.calls(), &repo, "395", "2 implement sessions are live"), "{}", out_text(&out));
}

#[test]
fn a_dead_dispatchs_slot_file_is_not_counted_and_a_dispatch_leaves_none() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let dir = f.home().join(".implement-dispatch-slots");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("elsewhere-12"), "").unwrap();
    let scenario = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 0);
}

// #2212: a repo's declared worker cap.

#[test]
fn a_worker_past_the_repos_declared_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "2 sudokupad-scripts workers are live, at the cap of 2 that docs/agents/dispatch.md declares; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn spec_runs_and_other_repos_workers_do_not_count_against_a_declared_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(r#"[{"name":"sudokupad-scripts-700","agent_status":"working"},{"name":"sudokupad-scripts-spec-701","agent_status":"working"},{"name":"sudokupad-art-702","agent_status":"working"},{"name":"sudokupad-scripts-703","agent_status":"done"}]"#);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_long_repo_names_workers_are_counted_under_their_cut_agent_names() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    declare_cap(&repo, DECLARED);
    // 32 characters with the `-700` suffix, as dispatch cuts them.
    f.set_agents(&sessions_of("sudokumaker-custom-constrain", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "at the cap of 2"), "{}", out_text(&out));
}

#[test]
fn a_declared_cap_that_cannot_be_read_refuses() {
    for text in [
        "- **Dispatch cap**: six workers at most.\n",
        "- **Dispatch cap**: at most 6 workers.\n- **Dispatch cap**: at most 7 workers.\n",
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokupad-scripts", "main");
        declare_cap(&repo, text);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "Dispatch cap"), "{text:?}: {}", out_text(&out));
    }
}

#[test]
fn await_slot_returns_once_a_slot_is_free() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20")]);
    let started = std::time::Instant::now();
    let out = std::thread::scope(|s| {
        let waiter = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario));
        std::thread::sleep(std::time::Duration::from_millis(700));
        assert!(!waiter.is_finished(), "returned while the repo's cap was reached");
        f.set_agents(&sessions_of("sudokupad-scripts", 0, 1));
        waiter.join().unwrap()
    });
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(started.elapsed() >= std::time::Duration::from_millis(700));
    assert!(!f.calls().contains("issue "), "{}", f.calls());
}

#[test]
fn await_slot_for_a_spec_run_ignores_the_worker_cap_and_a_failed_listing_is_no_slot() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents(&sessions_of("sudokupad-scripts", 0, 2));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let scenario = with(&default_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("cannot be counted"), "{}", out_text(&out));
}

#[test]
fn await_slot_for_a_spec_run_waits_at_the_spec_run_cap_and_gives_up_at_its_bound() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    f.set_agents(&spec_agents(8));
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20"), ("LANE_SLOT_WAIT_MS", "300")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &scenario);
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
    assert!(out_text(&out).contains("still no room after"), "{}", out_text(&out));
    assert!(out_text(&out).contains("8 spec runs are live"), "{}", out_text(&out));
    // A worker is not bound by the spec-run cap.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn await_slot_refuses_arguments_it_would_ignore() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    let r = repo.to_str().unwrap();
    for extra in [&["395"][..], &["--model", "opus"], &["--controller", "x"], &["--run", "x"], &["--slots", "2"], &["--clump"], &["--resume"], &["--spec", "x"]] {
        let args: Vec<&str> = ["--repo", r, "--await-slot"].iter().chain(extra).copied().collect();
        let out = f.dispatch(&args, &default_scenario());
        assert_eq!(out.status.code(), Some(1), "{extra:?}: {}", out_text(&out));
        assert!(out_text(&out).contains("--await-slot takes only"), "{extra:?}: {}", out_text(&out));
    }
}

// C4: the dispatch's own slot, held while it is still starting, and the lock
// it counts under.
#[test]
fn a_running_dispatch_holds_its_slot_until_its_agent_starts() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let slow = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1"), ("LANE_SEED_TRUST_DELAY_MS", "3000")]);
    let second = with(&default_scenario(), &[("IMPLEMENT_SESSION_CAP", "1")]);
    let slot = f.home().join(".implement-dispatch-slots/sudokumaker-custom-constrain-395");
    std::thread::scope(|s| {
        let first = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &slow));
        let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
        while !slot.exists() {
            assert!(std::time::Instant::now() < until, "the first dispatch took no slot");
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &second);
        assert!(out_text(&out).contains("1 implement sessions are live"), "{}", out_text(&out));
        assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
        let first = first.join().unwrap();
        assert!(first.status.success(), "{}", out_text(&first));
    });
}

#[test]
fn a_dispatch_counts_sessions_only_under_the_box_wide_cap_lock() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let mut holder = std::process::Command::new("flock").arg(f.home().join(".implement-dispatch-cap.lock")).args(["sleep", "5"]).spawn().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(300));
    let scenario = with(&default_scenario(), &[("LANE_CLAIM_LOCK_WAIT_MS", "200")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let _ = holder.kill();
    let _ = holder.wait();
    assert!(refused(&out, &f.calls(), &repo, "395", ".implement-dispatch-cap.lock"), "{}", out_text(&out));
}

// #2364: a ruling recorded in the run file waives one ticket's open-blocker hold.

// #2906: workers recorded only in run files count against the caps.

/// A run file `id` of `repo` with one clump per `(ticket, settled)`: a
/// subagent with its isolation worktree, `settled` marking a landed one.
fn write_run_file(f: &Fixture, id: &str, repo: &std::path::Path, clumps: &[(u32, bool)]) {
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    let rows: Vec<String> = clumps
        .iter()
        .map(|(t, settled)| {
            let landed = if *settled { r#""abc123""# } else { "null" };
            format!(
                r#"{{"tickets":[{t}],"workspace":"/w/.claude/worktrees/agent-a{t}","agent":"a{t}","kind":"subagent","landed":{landed},"closed":null}}"#
            )
        })
        .collect();
    let body = format!(r#"{{"run_id":"{id}","repo":"{}","clumps":[{}]}}"#, repo.display(), rows.join(","));
    std::fs::write(dir.join(format!("{id}.json")), body).unwrap();
}

#[test]
fn subagent_workers_only_in_run_files_count_against_the_box_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&sessions_of("other", 5, 20));
    write_run_file(&f, "run-a", &repo, &[(801, false), (802, false), (803, false)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 implement sessions are live, at the cap of 28"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn subagent_workers_only_in_run_files_count_against_the_declared_worker_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents("[]");
    write_run_file(&f, "run-a", &repo, &[(801, false), (802, false)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "2 sudokupad-scripts workers are live, at the cap of 2 that docs/agents/dispatch.md declares"), "{}", out_text(&out));
}

#[test]
fn settled_clumps_and_a_pane_already_listed_do_not_count_twice() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    // One live subagent and one landed; a pane worker of the same ticket as
    // the live clump is the same worker, so two counted would be wrong.
    f.set_agents(r#"[{"name":"sudokupad-scripts-801","agent_status":"working"}]"#);
    write_run_file(&f, "run-a", &repo, &[(801, false), (802, true)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn json_in_the_run_cache_that_is_no_run_file_is_passed_over() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    f.set_agents("[]");
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("burn.candidates.json"), "[1,2]").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_run_file_that_cannot_be_read_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    f.set_agents("[]");
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("run-bad.json"), "{not json").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "396", "run-bad.json"), "{}", out_text(&out));
}

#[test]
fn a_pane_clump_whose_pane_is_gone_does_not_count() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    f.set_agents("[]");
    // Two unsettled pane clumps at the declared cap of 2, one recorded before
    // `kind` was: their panes are gone, so herdr lists no worker for either.
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    let pane = |t: u32, kind: &str| {
        format!(r#"{{"tickets":[{t}],"workspace":"/w/.claude/worktrees/implement-{t}","agent":"sudokupad-scripts-{t}",{kind}"landed":null,"closed":null}}"#)
    };
    let body = format!(r#"{{"run_id":"old","repo":"{}","clumps":[{},{}]}}"#, repo.display(), pane(801, r#""kind":"pane","#), pane(802, ""));
    std::fs::write(dir.join("old.json"), body).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}
