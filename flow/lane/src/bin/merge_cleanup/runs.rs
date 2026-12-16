//! The run file's view of a worker: which clump holds a workspace, whether
//! its subagent is still working, and settling the clump once the workspace
//! is gone.

use super::*;
use serde_json::Value;
use std::path::PathBuf;

/// The clump of a run file whose workspace is a given worktree.
pub(super) struct RunClump {
    run_id: String,
    lowest: String,
    subagent: bool,
    settled: bool,
    pr_up: bool,
}

impl RunClump {
    /// A subagent the run file still shows working: unsettled, and no "PR up"
    /// recorded. A returned worker has reported, so its worktree may go.
    pub(super) fn is_live(&self) -> bool {
        self.subagent && !self.settled && !self.pr_up
    }

    pub(super) fn is_settled(&self) -> bool {
        self.settled
    }

    pub(super) fn name(&self) -> String {
        format!("run {} clump #{}", self.run_id, self.lowest)
    }
}

/// `$SPEC_RUN_CACHE_DIR` (a leading `~` expanded), else `~/.cache/spec-run`:
/// where `implement-spec/runfile.py` keeps its files.
fn run_dir(home: &str) -> PathBuf {
    match env::var("SPEC_RUN_CACHE_DIR") {
        Ok(d) if d == "~" => PathBuf::from(home),
        Ok(d) if d.starts_with("~/") => PathBuf::from(format!("{home}{}", &d[1..])),
        Ok(d) if !d.is_empty() => PathBuf::from(d),
        _ => PathBuf::from(format!("{home}/.cache/spec-run")),
    }
}

/// The clump registered with workspace `wt`, in any run file; a file that
/// cannot be read or parsed holds none.
pub(super) fn clump_holding(home: &str, wt: &str) -> Option<RunClump> {
    let want = lane::workers::canonical_workspace_path(wt);
    for entry in std::fs::read_dir(run_dir(home)).ok()?.filter_map(Result::ok) {
        let path = entry.path();
        if path.extension().is_none_or(|e| e != "json") {
            continue;
        }
        let Some(run) = std::fs::read_to_string(&path).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()) else { continue };
        let Some(clumps) = run["clumps"].as_array() else { continue };
        for c in clumps {
            let Some(ws) = c["workspace"].as_str() else { continue };
            if lane::workers::canonical_workspace_path(ws) != want {
                continue;
            }
            let lowest = c["tickets"].as_array().and_then(|t| t.iter().filter_map(Value::as_u64).min());
            let (Some(id), Some(lowest)) = (run["run_id"].as_str(), lowest) else { continue };
            return Some(RunClump {
                run_id: id.to_string(),
                lowest: lowest.to_string(),
                subagent: c["kind"].as_str() == Some("subagent"),
                settled: !c["landed"].is_null() || !c["closed"].is_null(),
                pr_up: c["pr_up"].as_u64().is_some_and(|n| n > 0),
            });
        }
    }
    None
}

impl Cleanup {
    /// Records the end of `clump` in its run file once its workspace and
    /// branch are gone: a PR landing as `runfile.py land` at the squash
    /// commit the PR left on the branch it merged into, anything else as
    /// `runfile.py close`. `true` when recorded.
    pub(super) fn settle(&self, path: &str, clump: &RunClump, merged: Option<&Merged>, b: &str, default: &str) -> bool {
        let script = env::var("MERGE_CLEANUP_RUNFILE").unwrap_or_else(|_| format!("{}/.agents/skills/implement-spec/runfile.py", self.home));
        let (id, n) = (clump.run_id.as_str(), clump.lowest.as_str());
        let what = format!("settling clump #{n} in run {id}");
        quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
        let landed = merged.and_then(|m| {
            let pr = m.pr.as_deref()?;
            let into = if m.slice { recorded_spec_base(path, b)? } else { default.to_string() };
            let grep = format!("--grep=(#{pr})$");
            quiet_stdout("git", &["-C", path, "log", "-1", "--format=%H", &grep, &format!("origin/{into}")]).filter(|s| !s.is_empty())
        });
        let ok = match (&landed, merged) {
            (Some(sha), _) => self.step(&what, "python3", &[&script, "land", id, "--clump", n, "--sha", sha]),
            (None, Some(m)) if m.pr.is_some() => {
                eprintln!("merge-cleanup: {} merged, but no squash commit naming it is on its base: not settled", m.by);
                false
            }
            (None, _) => {
                let reason = format!("cleaned up by merge-cleanup: {b} had no landing of its own");
                self.step(&what, "python3", &[&script, "close", id, "--clump", n, "--reason", &reason])
            }
        };
        if !ok {
            eprintln!("merge-cleanup: could not settle clump #{n} in run {id}; record it with {script}");
        }
        ok
    }
}
