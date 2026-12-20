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
    subagent_branch: Option<String>,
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

    pub(super) fn subagent_branch(&self) -> Option<&str> {
        self.subagent_branch.as_deref()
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

/// The clump registered with workspace `wt`, in any run file, or `Ok(None)`
/// when no run file holds it (or there is no run-file directory). The removal
/// guard reads a subagent's life here alone, since a subagent has no process of its own, so
/// anything that cannot be read is an `Err` naming it, never "holds none": a
/// `*.json` that is not JSON, or a run (an object with a `run_id`) whose
/// clumps cannot be read. Other JSON (a candidates list) is no run file and is
/// passed over, as `implement-dispatch`'s cap count passes it over.
pub(super) fn clump_holding(home: &str, wt: &str) -> Result<Option<RunClump>, String> {
    let dir = run_dir(home);
    let cannot = |e: std::io::Error| format!("the run files in {} cannot be read, so whether a subagent still works in it is unknown: {e}", dir.display());
    let entries = match std::fs::read_dir(&dir) {
        Ok(e) => e,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(cannot(e)),
    };
    let want = lane::worktree::canonical_workspace_path(wt);
    for entry in entries {
        let path = entry.map_err(cannot)?.path();
        if path.extension().is_none_or(|e| e != "json") {
            continue;
        }
        let bad = |why: String| format!("the run file {} cannot be read, so whether a subagent still works in it is unknown: {why}", path.display());
        let text = std::fs::read_to_string(&path).map_err(|e| bad(e.to_string()))?;
        let run: Value = serde_json::from_str(&text).map_err(|e| bad(e.to_string()))?;
        let Some(id) = run.get("run_id") else { continue };
        let id = id.as_str().ok_or_else(|| bad(format!("`run_id` is not a string: {id}")))?;
        let clumps = run["clumps"].as_array().ok_or_else(|| bad("`clumps` is not a list".to_string()))?;
        for c in clumps {
            let lowest = c["tickets"]
                .as_array()
                .and_then(|t| t.iter().map(Value::as_u64).collect::<Option<Vec<u64>>>())
                .and_then(|v| v.into_iter().min());
            let (Some(ws), Some(agent), Some(lowest)) = (c["workspace"].as_str(), c["agent"].as_str(), lowest) else {
                return Err(bad(format!("not a clump: {c}")));
            };
            if lane::worktree::canonical_workspace_path(ws) != want {
                continue;
            }
            // A clump from before `kind` was recorded is a subagent when its
            // workspace is the agent's isolation worktree, as run_schema.py
            // and implement-dispatch's cap count read it.
            let subagent = match c["kind"].as_str() {
                Some(k) => k == "subagent",
                None => Path::new(ws).file_name().and_then(|f| f.to_str()) == Some(&format!("agent-{agent}")),
            };
            let subagent_branch = match c.get("subagent_branch") {
                None | Some(Value::Null) => None,
                Some(Value::String(s)) if valid_subagent_branch(s) => Some(s.clone()),
                Some(other) => return Err(bad(format!("invalid `subagent_branch` in clump: {other}"))),
            };
            return Ok(Some(RunClump {
                run_id: id.to_string(),
                lowest: lowest.to_string(),
                subagent,
                settled: !c["landed"].is_null() || !c["closed"].is_null(),
                pr_up: c["pr_up"].as_u64().is_some_and(|n| n > 0),
                subagent_branch,
            }));
        }
    }
    Ok(None)
}

fn valid_subagent_branch(s: &str) -> bool {
    let Some(rest) = s.strip_prefix("subagent-") else { return false };
    !rest.is_empty() && !rest.chars().any(|c| c.is_whitespace() || c.is_control())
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
        let fetched = quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
        let landed = merged.and_then(|m| {
            let pr = m.pr.as_deref()?;
            let into = if m.slice { recorded_spec_base(path, b)? } else { default.to_string() };
            let grep = format!("--grep=(#{pr})$");
            quiet_stdout("git", &["-C", path, "log", "-1", "--format=%H", &grep, &format!("origin/{into}")]).filter(|s| !s.is_empty())
        });
        let ok = match (&landed, merged) {
            (Some(sha), _) => self.step(&what, "python3", &[&script, "land", id, "--clump", n, "--sha", sha]),
            (None, Some(m)) if m.pr.is_some() => {
                if fetched {
                    eprintln!("merge-cleanup: {} merged, but no squash commit naming it is on its base: not settled", m.by);
                } else {
                    eprintln!("merge-cleanup: {} merged, but git fetch origin failed, so its squash commit could not be looked for on its base: not settled", m.by);
                }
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
