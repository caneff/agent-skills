//! The session and worker caps, counted from the run files.

use super::*;

/// A run file `id` of `repo` with one clump per `(ticket, settled)`: a
/// subagent with its isolation worktree, `settled` marking a landed one.
pub(super) fn write_run_file(f: &Fixture, id: &str, repo: &std::path::Path, clumps: &[(u32, bool)]) {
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

/// `workers` unsettled subagent workers of a checkout named `repo`, in run
/// file `run-<repo>`; writing it again replaces the count.
fn set_workers(f: &Fixture, repo: &str, workers: u32) {
    let clumps: Vec<(u32, bool)> = (0..workers).map(|i| (700 + i, false)).collect();
    write_run_file(f, &format!("run-{repo}"), &std::path::Path::new("/r").join(repo), &clumps);
}

const DECLARED: &str = "# Dispatching workers\n\n- **Dispatch cap** (Chris, 2026-11-08): a controller has at most 2 workers out at once, and at most 1 whose tickets change the\n  same `*.user.js`; a new ticket waits for a slot.\n- **Other**: at most 99 workers.\n";

#[test]
fn a_plain_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_workers(&f, "other", 28);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 workers are live, at the cap of 28; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_slice_dispatch_at_the_session_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    set_workers(&f, "other", 28);
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "28 workers are live, at the cap of 28"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_dispatch_below_the_session_cap_goes_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_workers(&f, "other", 27);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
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

/// What the fake agent counter (`agents.py live`) answers.
fn set_live(f: &Fixture, n: usize) {
    std::fs::write(f.tmp.path().join("live.out"), format!("{n}\n")).unwrap();
}

// #3113: live non-idle agents outside any run file count against the session cap.

#[test]
fn live_agents_outside_any_run_file_hold_the_session_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_live(&f, 28);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "28 live agents, at the cap of 28"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_box_with_most_sessions_idle_has_room() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_live(&f, 1);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_agent_count_that_cannot_be_taken_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(f.tmp.path().join("live.fail"), "").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "could not count the live agents"), "{}", out_text(&out));
}

#[test]
fn an_agent_count_that_is_no_number_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(f.tmp.path().join("live.out"), "lots\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "not a count"), "{}", out_text(&out));
}

#[test]
fn await_slot_for_a_spec_run_counts_live_agents_too() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    set_live(&f, 28);
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20"), ("LANE_SLOT_WAIT_MS", "300")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &scenario);
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
    assert!(out_text(&out).contains("28 live agents"), "{}", out_text(&out));
}

// #2212: a repo's declared worker cap.

#[test]
fn a_worker_past_the_repos_declared_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    set_workers(&f, "sudokupad-scripts", 2);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "2 sudokupad-scripts workers are live, at the cap of 2 that docs/agents/dispatch.md declares; dispatch again when one lands"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn other_repos_workers_and_settled_clumps_do_not_count_against_a_declared_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    write_run_file(&f, "run-a", &std::path::Path::new("/r/sudokupad-scripts"), &[(700, false), (703, true)]);
    write_run_file(&f, "run-b", &std::path::Path::new("/r/sudokupad-art"), &[(702, false)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_long_repo_names_workers_are_counted_under_their_cut_names() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    declare_cap(&repo, DECLARED);
    // 32 characters with the `-700` suffix, as dispatch cuts them.
    set_workers(&f, "sudokumaker-custom-constraints", 2);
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
    set_workers(&f, "sudokupad-scripts", 2);
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20")]);
    let started = std::time::Instant::now();
    let out = std::thread::scope(|s| {
        let waiter = s.spawn(|| f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot"], &scenario));
        std::thread::sleep(std::time::Duration::from_millis(700));
        assert!(!waiter.is_finished(), "returned while the repo's cap was reached");
        set_workers(&f, "sudokupad-scripts", 1);
        waiter.join().unwrap()
    });
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(started.elapsed() >= std::time::Duration::from_millis(700));
    assert!(!f.calls().contains("issue "), "{}", f.calls());
}

#[test]
fn await_slot_for_a_spec_run_ignores_the_worker_cap_and_gives_up_at_the_session_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    set_workers(&f, "sudokupad-scripts", 2);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    set_workers(&f, "sudokupad-scripts", 28);
    let scenario = with(&default_scenario(), &[("LANE_SLOT_POLL_MS", "20"), ("LANE_SLOT_WAIT_MS", "300")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--await-slot", "--spec", "395"], &scenario);
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
    assert!(out_text(&out).contains("still no room after"), "{}", out_text(&out));
    assert!(out_text(&out).contains("28 workers are live"), "{}", out_text(&out));
}

#[test]
fn await_slot_refuses_arguments_it_would_ignore() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    let r = repo.to_str().unwrap();
    for extra in [&["395"][..], &["--model", "opus"], &["--run", "x"], &["--clump"], &["--spec", "x"]] {
        let args: Vec<&str> = ["--repo", r, "--await-slot"].iter().chain(extra).copied().collect();
        let out = f.dispatch(&args, &default_scenario());
        assert_eq!(out.status.code(), Some(1), "{extra:?}: {}", out_text(&out));
        assert!(out_text(&out).contains("--await-slot takes only"), "{extra:?}: {}", out_text(&out));
    }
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

#[test]
fn json_in_the_run_cache_that_is_no_run_file_is_passed_over() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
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
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join("run-bad.json"), "{not json").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "396", "run-bad.json"), "{}", out_text(&out));
}

#[test]
fn a_clump_that_is_no_subagent_does_not_count() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokupad-scripts", "main");
    declare_cap(&repo, DECLARED);
    // Two unsettled clumps at the declared cap of 2 that are no subagent, one
    // recorded before `kind` was: nothing runs them, so neither is a worker.
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    let old = |t: u32, kind: &str| {
        format!(r#"{{"tickets":[{t}],"workspace":"/w/.claude/worktrees/implement-{t}","agent":"sudokupad-scripts-{t}",{kind}"landed":null,"closed":null}}"#)
    };
    let body = format!(r#"{{"run_id":"old","repo":"{}","clumps":[{},{}]}}"#, repo.display(), old(801, r#""kind":"pane","#), old(802, ""));
    std::fs::write(dir.join("old.json"), body).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    // The control: the same two clumps as subagents are at the cap, so the
    // pass above is the kind check and not a fixture that never reaches it.
    write_run_file(&f, "old", &repo, &[(801, false), (802, false)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(!out.status.success() && out_text(&out).contains("2 sudokupad-scripts workers are live, at the cap of 2"), "{}", out_text(&out));
}

#[test]
fn a_clump_with_landed_false_or_a_misspelled_kind_refuses_the_count() {
    for (field, why) in [(r#""landed":false"#, "landed"), (r#""landed":null,"kind":"Subagent""#, "kind")] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokupad-scripts", "main");
        let dir = f.home().join(".cache/spec-run");
        std::fs::create_dir_all(&dir).unwrap();
        let body = format!(
            r#"{{"run_id":"bad","repo":"{}","clumps":[{{"tickets":[801],"workspace":"/w/agent-a1","agent":"a1",{field}}}]}}"#,
            repo.display()
        );
        std::fs::write(dir.join("bad.json"), body).unwrap();
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "bad.json") && out_text(&out).contains(why), "{why}: {}", out_text(&out));
    }
}
