//! The brief, trust seeding, the worker's session name and the send-to line.

use super::*;

/// What a resumed spec run's controller is told beyond `/implement-spec`'s own
/// text: its run file is kept, and the run is reopened, not started (#2131).
pub(crate) const RESUME_NOTE: &str = " -- Resumed run: its workspace and run file are kept; implement-spec/SKILL.md § Open the run says how to reopen it.";

/// Where a subagent worker writes its scratch files (#2920). Every subagent of
/// a session inherits that session's scratchpad, so without a folder per ticket
/// one worker reads a sibling's `seam.log` as its own. `lowest` is the
/// ticket the branch is named for.
pub(crate) fn scratch_note(lowest: &str) -> String {
    format!(
        " -- Scratch: sibling workers share your session's scratchpad, so keep every scratch file you would put there \
under `<scratchpad>/{lowest}/`, <scratchpad> being the directory your environment names."
    )
}

/// Review tier an `agy` subagent worker passes to `review_launch.py`, derived
/// from its own `--model` tier (`pro` for `flash`/`pro`, `inherit` for
/// `inherit`).
pub(crate) fn review_model_note(review_model: &str) -> String {
    format!(" -- Review wave: pass review_launch.py --review-model {review_model} (required on agy).")
}

/// Handles the hidden `--seed-trust <claude.json path> <workspace path>`
/// form: the critical section run under `flock`, standing in for the bash
/// subshell `{ ... } 9>"$lock"`. Sets `.projects[$wt].hasTrustDialogAccepted`
/// to true, preserving everything else in the file and its permissions —
/// bash's `mktemp` starts a replacement file at 0600, so the replacement
/// here matches the original file's mode instead of leaving `fs::write`'s
/// default, which would otherwise widen a 0600 `~/.claude.json` to 0644.
/// `LANE_SEED_TRUST_DELAY_MS`, set only by the concurrency test, holds the
/// critical section open long enough to prove two overlapping dispatches
/// actually serialize on the lock rather than through luck.
pub(crate) fn seed_trust(claude_json: &str, wt: &str) -> ExitCode {
    let fail = || {
        safe_println!("jq could not rewrite {claude_json}");
        ExitCode::FAILURE
    };
    let Ok(raw) = std::fs::read_to_string(claude_json) else { return fail() };
    let mode = std::fs::metadata(claude_json).ok().map(|m| m.permissions().mode());
    let Ok(mut value) = serde_json::from_str::<Value>(&raw) else { return fail() };
    if let Ok(ms) = env::var("LANE_SEED_TRUST_DELAY_MS") {
        if let Ok(ms) = ms.parse() {
            std::thread::sleep(std::time::Duration::from_millis(ms));
        }
    }
    let Some(obj) = value.as_object_mut() else { return fail() };
    let projects = obj.entry("projects").or_insert_with(|| Value::Object(Default::default()));
    let Some(projects) = projects.as_object_mut() else { return fail() };
    let entry = projects.entry(wt.to_string()).or_insert_with(|| Value::Object(Default::default()));
    let Some(entry) = entry.as_object_mut() else { return fail() };
    entry.insert("hasTrustDialogAccepted".to_string(), Value::Bool(true));

    let Ok(rendered) = serde_json::to_string_pretty(&value) else { return fail() };
    let tmp = format!(
        "{claude_json}.tmp-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    );
    if lane::atomic::replace(Path::new(claude_json), Path::new(&tmp), rendered.as_bytes(), mode, |_| {}).is_err() {
        return fail();
    }
    ExitCode::SUCCESS
}

/// Whether git ignores `path` in the checkout at `primary`. `check-ignore`
/// exits 0 (ignored) or 1 with no output (not ignored); anything else is git
/// failing, reported in git's own words.
pub(crate) fn path_is_ignored(primary: &str, path: &str) -> Result<bool, String> {
    let out = run_timeout("git", &["-C", primary, "check-ignore", "--", path], git_query_timeout())
        .map_err(|e| format!("git check-ignore {path} in {primary} could not run: {e}"))?;
    if out.success {
        Ok(true)
    } else if out.combined.trim().is_empty() {
        Ok(false)
    } else {
        Err(format!("git check-ignore {path} in {primary} failed: {}", out.combined.trim()))
    }
}

/// Keeps `.claude/worktrees/` out of `git status` in the primary checkout.
/// When git does not already ignore the workspace path, appends
/// `/.claude/worktrees/` to the repo's `info/exclude`: no commit in the target
/// repo, and it holds while another session edits `main`. A path already
/// ignored, by the repo's `.gitignore` or a global one, leaves the file alone.
/// A symlinked `.claude` is the untracked entry `git status` shows, and git
/// will not answer for paths beyond it, so that case checks and excludes
/// `/.claude` itself. Fails, rather than carrying on, when the path is still
/// not ignored after the write: a later `.gitignore` negation outranks
/// `info/exclude`, and a second dispatch finds the line already there.
pub(crate) fn ensure_workspaces_ignored(primary: &str, branch: &str) -> Result<(), String> {
    let symlinked = std::fs::symlink_metadata(Path::new(primary).join(".claude"))
        .map(|m| m.file_type().is_symlink())
        .unwrap_or(false);
    let (path, line) = if symlinked {
        (".claude".to_string(), "/.claude")
    } else {
        (format!(".claude/worktrees/{branch}"), "/.claude/worktrees/")
    };
    if path_is_ignored(primary, &path)? {
        return Ok(());
    }
    let rel = stdout_bounded("git", &["-C", primary, "rev-parse", "--git-path", "info/exclude"], git_query_timeout())?;
    let exclude = Path::new(primary).join(rel.trim());
    let old = match std::fs::read_to_string(&exclude) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(format!("could not read {}: {e}", exclude.display())),
    };
    if !old.lines().any(|l| l == line) {
        if let Some(dir) = exclude.parent() {
            std::fs::create_dir_all(dir).map_err(|e| format!("could not create {}: {e}", dir.display()))?;
        }
        let sep = if old.is_empty() || old.ends_with('\n') { "" } else { "\n" };
        std::fs::write(&exclude, format!("{old}{sep}{line}\n")).map_err(|e| format!("could not write {}: {e}", exclude.display()))?;
    }
    if path_is_ignored(primary, &path)? {
        Ok(())
    } else {
        Err(format!("{} lists {line} but git still does not ignore {path}", exclude.display()))
    }
}

/// The clump as a report names it: `#395 #396`.
pub(crate) fn numbered(ns: &[String]) -> String {
    ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")
}

/// A plain dispatch's one-line brief, what a pane is prompted with and what
/// `--subagent` prints. A subagent's controller is the bare word `subagent`;
/// a session name is quoted, since it can hold spaces.
/// The notes this run read, each empty or ` -- `-led, for the brief's tail.
pub(crate) struct Notes<'a> {
    pub(crate) summary: &'a str,
    pub(crate) waived: &'a str,
}

pub(crate) fn plain_brief(args: &Args, ns: &[String], tickets: &[Ticket], tier: &str, controller: &str, base: &Base, notes: &Notes) -> String {
    let controller = if args.subagent { controller.to_string() } else { format!("\"{controller}\"") };
    // The whole clump, lowest first: the worker builds every ticket in it and
    // its one PR closes them all.
    let marker = if tickets.iter().any(|t| t.chris_merges) { " --chris-merges" } else { "" };
    let run_flag = args.run.as_ref().map_or_else(String::new, |id| format!(" --run {id}"));
    let base_note = match base {
        Base::Slice { spec } => slice_note(spec),
        _ => String::new(),
    };
    // Only a clump carries the note: a lone ticket has no internal blockers,
    // no sibling shas and one report already.
    let note = if ns.len() > 1 { CLUMP_NOTE } else { "" };
    let Notes { summary, waived } = notes;
    format!("/implement {} --tier {tier} --controller {controller}{marker}{run_flag}{base_note}{summary}{note}{waived}", ns.join(" "))
}

pub(crate) fn json_str<'a>(v: &'a Value, path: &[&str]) -> Option<&'a str> {
    let mut cur = v;
    for p in path {
        cur = cur.get(p)?;
    }
    cur.as_str()
}

/// The worker's own Claude session name. herdr's own record of which
/// sessionId is attached to the agent this run just started
/// (`agent_session.value`) is the one authoritative link — matching on cwd
/// or pid alone can be fooled by another live session sharing the
/// worktree, or by a stale registry file left behind on a reused pid;
/// sessionId can't collide that way. A short retry covers herdr's own
/// read-after-write lag before it reports the session, bounded by
/// `SESSION_POLL_DEADLINE`. `None` on a miss — the report stays total, no
/// dispatch failure over it.
pub(crate) fn worker_session_name(home: &str, wt: &str, agent: &str) -> Option<String> {
    poll_worker_session_name(home, wt, agent, SESSION_POLL_DEADLINE, SESSION_POLL_INTERVAL, || {
        quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_POLL_CALL_TIMEOUT)
    })
}

/// Bound on how long `worker_session_name` polls for herdr's and the
/// session registry's records to appear — well inside the prompt wait's own
/// 120s timeout, so a slow session name never becomes a slow dispatch.
pub(crate) const SESSION_POLL_DEADLINE: std::time::Duration = std::time::Duration::from_secs(5);

/// Gap between polls. Wide enough that a genuine miss (the agent never gets
/// a session, not just late) doesn't spend the whole deadline hammering
/// `herdr agent list` — on a loaded box that spam is the exact problem this
/// poll exists to not make worse.
pub(crate) const SESSION_POLL_INTERVAL: std::time::Duration = std::time::Duration::from_millis(200);

/// The polling core of `worker_session_name`, with the herdr read injected
/// so a test can make it appear late without a real subprocess or a real
/// multi-second wait.
pub(crate) fn poll_worker_session_name(
    home: &str,
    wt: &str,
    agent: &str,
    deadline: std::time::Duration,
    interval: std::time::Duration,
    herdr_list: impl Fn() -> Option<String>,
) -> Option<String> {
    let start = std::time::Instant::now();
    loop {
        let name = herdr_list()
            .and_then(|out| herdr::parse_agents(&out))
            .and_then(|agents| agents.iter().find(|a| a.name() == agent).map(|a| a.session().to_string()).filter(|s| !s.is_empty()))
            .and_then(|session_id| sessions::live_in(Path::new(home), wt).into_iter().find(|s| s.session_id == session_id).map(|s| s.name).filter(|n| !n.is_empty()));
        if let Some(name) = name {
            return Some(name);
        }
        if start.elapsed() >= deadline {
            return None;
        }
        std::thread::sleep(interval);
    }
}

/// The report's address line: the name `SendMessage` accepts (the Claude
/// session name, never the herdr agent name), or, when the lookup still
/// missed after its bounded retry, where to find the worker meanwhile.
pub(crate) fn send_to_line(session: Option<&str>, prefix: &str, ticket: &str) -> String {
    match session {
        Some(name) => format!("send to (SendMessage): {name}"),
        None => format!("send to (SendMessage): not registered yet; ListAgents shows it as {prefix}-{ticket}-…"),
    }
}

/// The pid of the controller's own session record, to write its
/// `<pid>.workers.jsonl` sidecar. Three ways, cheapest first: the
/// sessionId captured while deriving the controller from this process's own
/// ancestry (set only when `--controller` was not passed); a live session
/// already named `controller` (an explicit `--controller <session name>`, or
/// a derived controller with no herdr agent); or, last, the same herdr-agent
/// hop `resolve-controller` makes — `herdr agent list` for `controller`'s
/// `agent_session.value`, then that session's own live record. `None` when
/// none of the three finds a live session: the worker is still dispatched,
/// the record is just not written, and a `/clear` on that controller session
/// restores nothing for it.
pub(crate) fn resolve_controller_pid(home: &Path, controller_session: &str, controller: &str) -> Option<String> {
    if let Some(s) = sessions::find_live_by_session_id(home, controller_session) {
        return Some(s.pid);
    }
    if let Some(s) = sessions::find_live_by_name(home, controller) {
        return Some(s.pid);
    }
    let listing = quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_QUERY_TIMEOUT)?;
    let agents = herdr::parse_agents(&listing)?;
    let agent = agents.iter().find(|a| a.given_name() == Some(controller))?;
    sessions::find_live_by_session_id(home, agent.session()).map(|s| s.pid)
}

/// What must hold before a pane can be briefed: a herdr server, an onboarded
/// claude and a free agent name.
pub(crate) fn pane_preconditions(claude_json_path: &str, agent: &str) -> Result<(), ExitCode> {
    let status_out = quiet_stdout_timeout("herdr", &["status", "--json"], HERDR_QUERY_TIMEOUT).unwrap_or_default();
    let running = serde_json::from_str::<Value>(&status_out)
        .ok()
        .and_then(|v| v.get("server").and_then(|s| s.get("running")).and_then(Value::as_bool))
        .unwrap_or(false);
    if !running {
        return Err(die("no herdr server is running (herdr status)"));
    }
    let onboarded = std::fs::read_to_string(claude_json_path)
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| v.get("hasCompletedOnboarding").and_then(Value::as_bool))
        .unwrap_or(false);
    if !onboarded {
        return Err(die(format!("claude onboarding is not complete in {claude_json_path}; a brief would land in its dialog")));
    }

    if quiet_ok_timeout("herdr", &["agent", "get", agent], HERDR_QUERY_TIMEOUT) {
        return Err(die(format!("herdr agent {agent} already exists")));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};
    use tempfile::TempDir;

    #[test]
    fn polls_past_herdrs_read_after_write_lag_past_100ms() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let wt = tmp.path().join("wt");
        std::fs::create_dir_all(&wt).unwrap();
        std::fs::create_dir_all(home.join(".claude/sessions")).unwrap();
        let pid = std::process::id();
        let proc_start = lane::proc_info::read_stat(pid as i32).unwrap().start;
        std::fs::write(
            home.join(".claude/sessions").join(format!("{pid}.json")),
            format!(
                r#"{{"pid":{pid},"cwd":"{}","sessionId":"sess-1","name":"skills-worker","procStart":"{proc_start}"}}"#,
                wt.display()
            ),
        )
        .unwrap();

        let start = Instant::now();
        let herdr_json = r#"{"result":{"agents":[{"agent":"implement-836","agent_session":{"value":"sess-1"}}]}}"#;
        let herdr_list = move || {
            if start.elapsed() < Duration::from_millis(120) {
                None
            } else {
                Some(herdr_json.to_string())
            }
        };

        let name = poll_worker_session_name(
            home.to_str().unwrap(),
            wt.to_str().unwrap(),
            "implement-836",
            Duration::from_secs(2),
            Duration::from_millis(20),
            herdr_list,
        );
        assert_eq!(name.as_deref(), Some("skills-worker"));
    }

    #[test]
    fn polls_past_the_session_registrys_own_write_lag_past_100ms() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let wt = tmp.path().join("wt");
        std::fs::create_dir_all(&wt).unwrap();
        std::fs::create_dir_all(home.join(".claude/sessions")).unwrap();
        let pid = std::process::id();
        let proc_start = lane::proc_info::read_stat(pid as i32).unwrap().start;
        // herdr answers immediately with the agent's sessionId; the
        // SessionStart hook that writes the registry file is the one that's
        // late here, not herdr.
        let herdr_json = r#"{"result":{"agents":[{"agent":"implement-836","agent_session":{"value":"sess-1"}}]}}"#;
        let herdr_list = move || Some(herdr_json.to_string());

        let start = Instant::now();
        let session_file = home.join(".claude/sessions").join(format!("{pid}.json"));
        let cwd = wt.display().to_string();
        let writer = std::thread::spawn(move || {
            while start.elapsed() < Duration::from_millis(120) {
                std::thread::sleep(Duration::from_millis(5));
            }
            std::fs::write(
                &session_file,
                format!(r#"{{"pid":{pid},"cwd":"{cwd}","sessionId":"sess-1","name":"skills-worker","procStart":"{proc_start}"}}"#),
            )
            .unwrap();
        });

        let name = poll_worker_session_name(
            home.to_str().unwrap(),
            wt.to_str().unwrap(),
            "implement-836",
            Duration::from_secs(2),
            Duration::from_millis(20),
            herdr_list,
        );
        writer.join().unwrap();
        assert_eq!(name.as_deref(), Some("skills-worker"));
    }

    #[test]
    fn a_persistent_miss_gives_up_within_its_stated_bound() {
        let tmp = TempDir::new().unwrap();
        let start = Instant::now();
        let name = poll_worker_session_name(
            tmp.path().to_str().unwrap(),
            "/nowhere",
            "implement-836",
            Duration::from_millis(300),
            Duration::from_millis(20),
            || None,
        );
        assert_eq!(name, None);
        assert!(start.elapsed() < Duration::from_millis(900), "took {:?}", start.elapsed());
        assert_eq!(SESSION_POLL_DEADLINE, Duration::from_secs(5), "the stated bound, in --help");
    }

    #[test]
    fn the_fallback_names_the_workers_own_prefix() {
        assert_eq!(
            send_to_line(None, "spec", "195"),
            "send to (SendMessage): not registered yet; ListAgents shows it as spec-195-…"
        );
        assert_eq!(send_to_line(Some("implement-9-ab"), "implement", "9"), "send to (SendMessage): implement-9-ab");
    }
}
