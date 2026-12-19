//! `controller-restore`: the `SessionStart` hook that restores what a
//! `/clear` wipes from a controller's context. `/clear` kills the context,
//! not the process — the session's pid, and the sibling
//! `<pid>.workers.jsonl` file `implement-dispatch` appended a record to for
//! every worker it started under this session, both survive it. This hook
//! reads that file, asks herdr which of those workers' agents are still
//! alive and `gh` whether each branch has an open or merged PR, and prints
//! one line per worker naming what to do next. It never re-sends a brief,
//! never writes anything but its own stdout, and rearms nothing: the printed
//! state is what the resumed context acts on.
//!
//! Run with no arguments, fed the hook's JSON on stdin (as Claude Code's
//! `SessionStart` hook contract does); everything it prints becomes context
//! for the session that starts. Silent (exit 0, nothing on stdout) whenever
//! there is nothing to restore, so a session that has never dispatched a
//! worker is unaffected.

use lane::restore::{self, Survey};
use lane::sessions;
use lane::workers::{self, adoption};
use lane::{proc_info, safe_println};
use serde_json::Value;
use std::io::Read;
use std::path::Path;
use std::time::Duration;

/// The single deadline every query this run makes shares, kept under the
/// hook's own 15s timeout in `flow/claude/settings.json`: a fixed 10s per
/// call (one herdr call plus one gh call per worker) could outlive that
/// timeout with two or more workers, and the hook's `|| true` swallowed the
/// kill silently.
const HOOK_BUDGET: Duration = Duration::from_secs(12);

/// Whether the hook's stdin JSON names a subagent run — a `Task` subagent's
/// own session start fires the same hook, and it controls nothing of its
/// own to restore. Checked under both spellings a hook payload might carry
/// (`agent_id`, and `agentId` as
/// `flow/claude/hooks/worker-stop-outstanding-lib.sh` reads it from a transcript payload) — reading only one risked injecting
/// a parent session's "You control …" lines into every subagent's context
/// under the other.
fn is_subagent(stdin: &str) -> bool {
    let Ok(v) = serde_json::from_str::<Value>(stdin) else { return false };
    for key in ["agent_id", "agentId"] {
        if v.get(key).is_some_and(|v| !v.is_null() && v.as_str() != Some("")) {
            return true;
        }
    }
    false
}

fn main() {
    let mut stdin = String::new();
    let _ = std::io::stdin().read_to_string(&mut stdin);
    if is_subagent(&stdin) {
        return;
    }

    let home = std::env::var("HOME").unwrap_or_default();
    let home = Path::new(&home);
    let self_pid = std::process::id() as i32;
    let Some(ancestor) = proc_info::parent_pid(self_pid) else { return };
    let Some(own_pid) = sessions::find_own_pid(home, ancestor) else { return };

    // A dead controller's workers, offered to this session when their
    // workspaces sit under its cwd. Printed only; `controller-adopt` does the
    // move. Strictly under: a worker's own session runs in its workspace, and
    // an orphan is never told to adopt itself.
    let cwd = std::env::current_dir().map(|p| p.display().to_string()).unwrap_or_default();
    if !cwd.is_empty() {
        let cwd = workers::canonical_workspace_path(&cwd);
        for (pid, record) in adoption::orphans(home).iter().filter(|(_, r)| r.workspace != cwd && sessions::in_tree(&r.workspace, &cwd)) {
            safe_println!("{}", restore::orphan_line(pid, record));
        }
    }

    let records = workers::read(home, &own_pid);
    if records.is_empty() {
        return;
    }
    // `find_own_pid` already proved `own_pid` alive with a matching
    // starttime, so re-reading it here gets the exact string every fresh
    // record must carry — a pid whose `/proc` entry is gone between that
    // check and this one reads as `own_start` empty, which `drop_stale`
    // treats as "prove nothing", not "trust everything".
    let own_start = own_pid.parse::<i32>().ok().and_then(proc_info::read_stat).map(|s| s.start).unwrap_or_default();
    let (records, dropped) = restore::drop_stale(records, &own_start);
    if dropped > 0 {
        safe_println!("dropped {dropped} stale worker record(s): recorded under a pid this session does not own");
    }
    if records.is_empty() {
        return;
    }

    // `Survey` shares one deadline across all its queries, not a fixed timeout
    // per call; `HOOK_BUDGET` says why.
    let survey = Survey::start(HOOK_BUDGET);
    for record in &records {
        safe_println!("{}", survey.line(record));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn is_subagent_true_for_either_spelling_of_a_non_empty_agent_id() {
        assert!(is_subagent(r#"{"agent_id":"sub-1"}"#));
        assert!(is_subagent(r#"{"agentId":"sub-1"}"#));
        assert!(!is_subagent(r#"{"agent_id":""}"#));
        assert!(!is_subagent(r#"{"agentId":""}"#));
        assert!(!is_subagent(r#"{"agent_id":null}"#));
        assert!(!is_subagent(r#"{"hook_event_name":"SessionStart"}"#));
        assert!(!is_subagent(""));
        assert!(!is_subagent("not json"));
    }
}
