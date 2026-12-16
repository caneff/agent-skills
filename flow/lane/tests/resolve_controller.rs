//! Contract tests for `resolve-controller`: a herdr agent name is
//! resolved to the live Claude session name at send time, through the fake
//! `herdr agent list` and a scratch `~/.claude/sessions`.

mod support;
use std::os::unix::net::UnixListener;
use support::{out_text, stdout, Fixture};

fn resolve(f: &Fixture, arg: &str) -> std::process::Output {
    resolve_with_env(f, arg, &[])
}

/// The one place that builds the `resolve-controller` `Command`: every test
/// that needs an extra environment variable (`HERDR_LIST_FAIL`, say) adds it
/// here instead of re-inlining the base environment.
fn resolve_with_env(f: &Fixture, arg: &str, extra_env: &[(&str, &str)]) -> std::process::Output {
    resolve_cmd(f, arg, extra_env, None)
}

/// `resolve-controller` run from inside `dir`, as a worker runs it.
fn resolve_in(f: &Fixture, arg: &str, dir: &std::path::Path) -> std::process::Output {
    resolve_cmd(f, arg, &[], Some(dir))
}

fn resolve_cmd(f: &Fixture, arg: &str, extra_env: &[(&str, &str)], dir: Option<&std::path::Path>) -> std::process::Output {
    let mut cmd = std::process::Command::new(env!("CARGO_BIN_EXE_resolve-controller"));
    cmd.arg(arg)
        .env_clear()
        .env("PATH", f.path_env())
        .env("HOME", f.home())
        .env("CALL_LOG", f.call_log())
        .env("HERDR_AGENTS", f.agents_file());
    for (k, v) in extra_env {
        cmd.env(k, v);
    }
    if let Some(d) = dir {
        cmd.current_dir(d);
    }
    cmd.output().unwrap()
}

/// This test process stands in for the live session `name` / `id`, with its
/// messaging socket listening: the returned listener is the session's inbox.
fn live_session(f: &Fixture, id: &str, name: &str) -> UnixListener {
    let sock = f.tmp.path().join("cc-socks").join("controller.sock");
    std::fs::create_dir_all(sock.parent().unwrap()).unwrap();
    let _ = std::fs::remove_file(&sock);
    let listener = UnixListener::bind(&sock).unwrap();
    write_session(f, id, name, Some(&sock));
    listener
}

/// The session record alone, `socket` being its `messagingSocketPath` or none.
fn write_session(f: &Fixture, id: &str, name: &str, socket: Option<&std::path::Path>) {
    let pid = std::process::id() as i32;
    let stat = lane::proc_info::read_stat(pid).unwrap();
    std::fs::create_dir_all(f.home().join(".claude/sessions")).unwrap();
    let socket = socket.map_or(String::new(), |s| format!(r#","messagingSocketPath":"{}""#, s.display()));
    std::fs::write(
        f.session_file(),
        format!(r#"{{"pid":{pid},"sessionId":"{id}","procStart":"{}","name":"{name}"{socket}}}"#, stat.start),
    )
    .unwrap();
}

#[test]
fn a_herdr_agent_name_resolves_to_the_sessions_current_name() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-1"}}]"#);
    let _inbox = live_session(&f, "sid-1", "controller-50");
    let out = resolve(&f, "skills-dc");
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "controller-50");
}

/// Records one dispatched worker under the live test-process session, as
/// `implement-dispatch` does, with its workspace at `workspace`.
fn record_worker(f: &Fixture, workspace: &std::path::Path) {
    record_worker_started(f, workspace, &f.own_proc_start());
}

fn record_worker_started(f: &Fixture, workspace: &std::path::Path, proc_start: &str) {
    let pid = std::process::id();
    let rec = serde_json::json!({
        "agent": "w", "tickets": ["94"], "branch": "implement-94",
        "workspace": lane::workers::canonical_workspace_path(&workspace.display().to_string()),
        "repo": "o/r", "cleanup": "c", "chris_merges": false, "dispatched_at": "",
        "proc_start": proc_start,
    });
    std::fs::write(f.home().join(".claude/sessions").join(format!("{pid}.workers.jsonl")), format!("{rec}\n")).unwrap();
}

#[test]
fn a_controller_and_a_worker_sharing_a_name_resolve_to_the_controllers_session() {
    let f = Fixture::new();
    // Slice #94's herdr agent is named like the controller's session; the
    // agent's own session is not live, so the old herdr-name-first order
    // printed an error (or, with a live worker, the worker).
    f.set_agents(r#"[{"name":"penpa-edit-94","agent_session":{"value":"sid-worker"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "penpa-edit-94");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker(&f, &ws);
    let out = resolve_in(&f, "penpa-edit-94", &ws);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "penpa-edit-94");
}

#[test]
fn a_controller_named_by_its_herdr_agent_resolves_from_the_workers_workspace() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"ctl-agent","agent_session":{"value":"sid-ctl"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "ctl-session");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker(&f, &ws);
    // Recorded first: the answer is the recorded session even beside a stale
    // agent listing, and the name asked for is the agent that session runs.
    let out = resolve_in(&f, "ctl-agent", &ws);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "ctl-session");
}

#[test]
fn a_record_whose_pid_was_reused_by_another_process_is_not_the_controller() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"penpa-edit-94","agent_session":{"value":"sid-worker"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "penpa-edit-94");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker_started(&f, &ws, "1");
    let out = resolve_in(&f, "penpa-edit-94", &ws);
    assert!(!out.status.success(), "a stale record answered: {}", out_text(&out));
}

#[test]
fn the_recorded_controller_is_found_from_inside_the_workspace_but_not_from_above_it() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"penpa-edit-94","agent_session":{"value":"sid-worker"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "penpa-edit-94");
    let ws = f.tmp.path().join("outer/ws");
    let inside = ws.join("sub/dir");
    std::fs::create_dir_all(&inside).unwrap();
    record_worker(&f, &ws);
    let out = resolve_in(&f, "penpa-edit-94", &inside);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "penpa-edit-94");
    // A directory above the workspace is not a worker running in it.
    let out = resolve_in(&f, "penpa-edit-94", ws.parent().unwrap());
    assert!(!out.status.success(), "a parent of the workspace matched: {}", out_text(&out));
}

#[test]
fn a_recorded_controller_session_is_not_used_for_a_name_it_does_not_bear() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"other-agent","agent_session":{"value":"sid-other"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "ctl-name");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker(&f, &ws);
    let out = resolve_in(&f, "other-agent", &ws);
    assert!(!out.status.success(), "a recorded controller must not answer for another name: {}", out_text(&out));
}

#[test]
fn the_same_agent_resolves_to_the_new_name_after_a_restart_renames_the_session() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-1"}}]"#);
    let _a = live_session(&f, "sid-1", "controller-47");
    assert_eq!(stdout(&resolve(&f, "skills-dc")), "controller-47");
    let _b = live_session(&f, "sid-1", "controller-50");
    assert_eq!(stdout(&resolve(&f, "skills-dc")), "controller-50");
}

#[test]
fn a_session_name_a_live_session_bears_resolves_to_itself() {
    let f = Fixture::new();
    let _inbox = live_session(&f, "sid-1", "skills-ctl");
    let out = resolve(&f, "skills-ctl");
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "skills-ctl");
}

#[test]
fn an_agent_whose_session_is_not_live_is_an_error_not_a_guess() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-gone"}}]"#);
    let _inbox = live_session(&f, "sid-1", "controller-50");
    let out = resolve(&f, "skills-dc");
    assert!(!out.status.success() && stdout(&out).is_empty(), "{}", out_text(&out));
}

#[test]
fn a_name_that_is_neither_an_agent_nor_a_live_session_is_an_error() {
    let f = Fixture::new();
    let _inbox = live_session(&f, "sid-1", "controller-50");
    let out = resolve(&f, "controller-47");
    assert!(!out.status.success() && stdout(&out).is_empty(), "{}", out_text(&out));
}

#[test]
fn an_unnamed_agent_is_not_addressable_by_its_kind() {
    let f = Fixture::new();
    f.set_agents(r#"[{"agent":"claude","agent_session":{"value":"sid-1"}}]"#);
    let _inbox = live_session(&f, "sid-1", "controller-50");
    let out = resolve(&f, "claude");
    assert!(!out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_failed_agent_listing_is_reported_as_such_and_never_falls_through_to_a_session_name() {
    let f = Fixture::new();
    let _inbox = live_session(&f, "sid-1", "skills-dc");
    let out = resolve_with_env(&f, "skills-dc", &[("HERDR_LIST_FAIL", "true")]);
    assert!(!out.status.success() && stdout(&out).is_empty(), "{}", out_text(&out));
    assert!(String::from_utf8_lossy(&out.stderr).contains("herdr agent list failed"), "{}", out_text(&out));
}

#[test]
fn a_controller_whose_socket_accepts_connections_resolves_and_is_sent_nothing() {
    let f = Fixture::new();
    let inbox = live_session(&f, "sid-1", "skills-ctl");
    let out = resolve(&f, "skills-ctl");
    assert!(out.status.success(), "{}", out_text(&out));
    // The check connected, and wrote nothing before closing: a ping would cost
    // the controller a turn.
    inbox.set_nonblocking(true).unwrap();
    let (mut conn, _) = inbox.accept().expect("resolve-controller never connected to the socket");
    conn.set_nonblocking(false).unwrap();
    let mut got = Vec::new();
    std::io::Read::read_to_end(&mut conn, &mut got).unwrap();
    assert!(got.is_empty(), "resolve-controller sent {got:?} to the socket");
}

#[test]
fn a_live_record_with_no_socket_path_is_unreachable_and_says_so() {
    let f = Fixture::new();
    write_session(&f, "sid-1", "skills-ctl", None);
    let out = resolve(&f, "skills-ctl");
    assert_eq!(out.status.code(), Some(1), "{}", out_text(&out));
    assert!(stdout(&out).is_empty(), "{}", out_text(&out));
    let err = String::from_utf8_lossy(&out.stderr);
    // The ruling asks for the path: with no socket key, the record file is the path there is.
    let record = format!("{}.json", std::process::id());
    assert!(err.contains("messagingSocketPath") && err.contains(&record), "{err}");
}

#[test]
fn a_socket_directory_that_moved_is_unreachable_and_names_the_path_and_error() {
    let f = Fixture::new();
    let gone = f.tmp.path().join("cc-socks-moved/controller.sock");
    write_session(&f, "sid-1", "skills-ctl", Some(&gone));
    let out = resolve(&f, "skills-ctl");
    assert_eq!(out.status.code(), Some(1), "{}", out_text(&out));
    assert!(stdout(&out).is_empty(), "{}", out_text(&out));
    let err = String::from_utf8_lossy(&out.stderr);
    assert!(err.contains(&gone.display().to_string()) && err.contains("No such file"), "{err}");
}

#[test]
fn a_stale_socket_file_nobody_listens_on_is_unreachable() {
    let f = Fixture::new();
    // Bound, then the listener dropped: the file stays and refuses connections,
    // which an existence check would pass.
    let sock = f.tmp.path().join("cc-socks").join("controller.sock");
    drop(live_session(&f, "sid-1", "skills-dc"));
    assert!(sock.exists());
    f.set_agents(r#"[{"name":"skills-ctl","agent_session":{"value":"sid-1"}}]"#);
    let out = resolve(&f, "skills-ctl");
    assert_eq!(out.status.code(), Some(1), "{}", out_text(&out));
    assert!(stdout(&out).is_empty(), "{}", out_text(&out));
    let err = String::from_utf8_lossy(&out.stderr);
    assert!(err.contains(&sock.display().to_string()) && err.contains("refused"), "{err}");
}

/// A second live session, a `sleep` child, killed on drop so a panic leaks
/// nothing.
struct Twin(std::process::Child);

impl Drop for Twin {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

/// A second live session bearing `name`, in `/twin/cwd`.
fn second_live_session(f: &Fixture, name: &str) -> Twin {
    let twin = Twin(std::process::Command::new("sleep").arg("60").spawn().unwrap());
    let pid = twin.0.id() as i32;
    let start = lane::proc_info::read_stat(pid).unwrap().start;
    let rec = serde_json::json!({"pid": pid, "sessionId": "sid-twin", "procStart": start, "name": name, "cwd": "/twin/cwd"});
    std::fs::write(f.home().join(".claude/sessions").join(format!("{pid}.json")), rec.to_string()).unwrap();
    twin
}

/// Exit 1, nothing printed, and both matches named with pid and cwd.
fn assert_refused_as_ambiguous(out: &std::process::Output, twin: u32) {
    assert_eq!(out.status.code(), Some(1), "{}", out_text(out));
    assert!(stdout(out).is_empty(), "{}", out_text(out));
    let err = String::from_utf8_lossy(&out.stderr);
    let me = std::process::id();
    assert!(err.contains(&format!("pid {me} (cwd ")) && err.contains(&format!("pid {twin} (cwd /twin/cwd)")), "{err}");
}

#[test]
fn a_name_two_live_sessions_bear_is_refused_naming_both() {
    let f = Fixture::new();
    let _inbox = live_session(&f, "sid-1", "triage");
    let twin = second_live_session(&f, "triage");
    assert_refused_as_ambiguous(&resolve(&f, "triage"), twin.0.id());
}

#[test]
fn a_recorded_controller_whose_name_another_live_session_bears_is_refused() {
    let f = Fixture::new();
    let _inbox = live_session(&f, "sid-ctl", "triage");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker(&f, &ws);
    let twin = second_live_session(&f, "triage");
    assert_refused_as_ambiguous(&resolve_in(&f, "triage", &ws), twin.0.id());
}

#[test]
fn a_herdr_agent_name_resolves_through_its_session_id_despite_a_name_collision() {
    let f = Fixture::new();
    f.set_agents(r#"[{"name":"skills-dc","agent_session":{"value":"sid-1"}}]"#);
    let _inbox = live_session(&f, "sid-1", "triage");
    let _twin = second_live_session(&f, "triage");
    let out = resolve(&f, "skills-dc");
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "triage");
}

#[test]
fn a_recorded_controller_named_by_its_herdr_agent_resolves_despite_a_name_collision() {
    let f = Fixture::new();
    // The agent name is also the shared session name, so only the match by
    // agent keeps the refusal away.
    f.set_agents(r#"[{"name":"triage","agent_session":{"value":"sid-ctl"}}]"#);
    let _inbox = live_session(&f, "sid-ctl", "triage");
    let ws = f.tmp.path().join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    record_worker(&f, &ws);
    let _twin = second_live_session(&f, "triage");
    let out = resolve_in(&f, "triage", &ws);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(stdout(&out), "triage");
}
