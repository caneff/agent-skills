//! The session cap (the larger of the run files' workers and the live claude/agy processes), the worker cap (run files), and `--await-slot`.

use super::*;

/// How many unsettled workers or live claude/agy processes the box may hold: the session cap (#2152, `implement/references/pr.md` § The PR).
/// `IMPLEMENT_SESSION_CAP` overrides it for tests.
pub(crate) const SESSION_CAP: usize = 28;

pub(crate) fn session_cap() -> Result<usize, String> {
    match env::var("IMPLEMENT_SESSION_CAP") {
        Err(env::VarError::NotPresent) => Ok(SESSION_CAP),
        Ok(v) => v.parse().map_err(|_| format!("IMPLEMENT_SESSION_CAP is not a number: '{v}'")),
        Err(e) => Err(format!("IMPLEMENT_SESSION_CAP cannot be read: {e}")),
    }
}

/// The name this command gives the worker of ticket `<n>` in the checkout
/// named `repo_name`, `<repo>-<n>`: the repo's name is cut so the whole fits
/// 32 characters. A worker is counted under it, so one repo's workers are
/// told apart from another's.
pub(crate) fn agent_name(repo_name: &str, suffix: &str) -> String {
    let cut = 32usize.saturating_sub(suffix.len());
    let repo_part: String = repo_name.chars().take(cut).collect();
    format!("{repo_part}{suffix}")
}

/// Whether `name` is an implement worker of the checkout named `repo_name`:
/// exactly the name this command gives ticket `<n>` there.
pub(crate) fn is_worker_of(name: &str, repo_name: &str) -> bool {
    name.rsplit_once('-').is_some_and(|(_, n)| !n.is_empty() && n.chars().all(|c| c.is_ascii_digit()) && agent_name(repo_name, &format!("-{n}")) == name)
}

/// The lock over counting the live workers, box-wide: two dispatches never
/// both count the same free slot.
pub(crate) fn cap_lock() -> Result<ClaimLock, String> {
    let path = format!("{}/.implement-dispatch-cap.lock", env::var("HOME").unwrap_or_default());
    ClaimLock::acquire(&path, &format!("pid {} counting workers", std::process::id()))
}

/// The run files' unsettled subagent clumps as the worker names they count
/// under: the name this command gives the clump's lowest ticket in the run's
/// repo. A subagent is no process of its own, so its run file is the only
/// place it shows; a clump of another kind (an old pane clump) counts nothing.
/// A clump with no `kind` (a run file older than the field) is a subagent
/// when its workspace is `agent-<its agent>`, as `run_schema.py` reads it. A
/// clump is settled once it has landed or closed.
/// A file that claims to be a run (a JSON object with a `run_id`) and cannot be
/// read as one is an `Err`, never zero; other JSON in the directory (a
/// candidates list) is no run file and is passed over. Only `*.json` files are
/// read, so lock and temporary files are not.
pub(crate) fn run_file_workers() -> Result<Vec<String>, String> {
    let dir = run_file_path("x").parent().map(Path::to_path_buf).unwrap_or_default();
    let entries = match std::fs::read_dir(&dir) {
        Ok(e) => e,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(format!("{} cannot be read, so the workers in the run files cannot be counted: {e}", dir.display())),
    };
    let mut names = Vec::new();
    for entry in entries {
        let path = entry.map_err(|e| format!("{} cannot be read, so the workers in the run files cannot be counted: {e}", dir.display()))?.path();
        if path.extension().and_then(|e| e.to_str()) != Some("json") {
            continue;
        }
        let bad = |why: String| format!("could not read the run file {}, so the workers in it cannot be counted: {why}", path.display());
        let text = std::fs::read_to_string(&path).map_err(|e| bad(e.to_string()))?;
        let run: Value = serde_json::from_str(&text).map_err(|e| bad(e.to_string()))?;
        if run.get("run_id").is_none() {
            continue;
        }
        let repo = run["repo"].as_str().and_then(|r| Path::new(r).file_name()).and_then(|f| f.to_str()).unwrap_or("");
        let clumps = run["clumps"].as_array().ok_or_else(|| bad("`clumps` is not a list".to_string()))?;
        for c in clumps {
            let lowest = c["tickets"]
                .as_array()
                .and_then(|t| t.iter().map(Value::as_u64).collect::<Option<Vec<u64>>>())
                .and_then(|v| v.into_iter().min());
            let (Some(agent), Some(lowest)) = (c["agent"].as_str(), lowest) else {
                return Err(bad(format!("not a clump: {c}")));
            };
            if !c["landed"].is_null() || !c["closed"].is_null() {
                continue;
            }
            let subagent = match c["kind"].as_str() {
                Some(k) => k == "subagent",
                None => c["workspace"].as_str().and_then(|w| Path::new(w).file_name()).and_then(|f| f.to_str()) == Some(&format!("agent-{agent}")),
            };
            if subagent {
                names.push(agent_name(repo, &format!("-{lowest}")));
            }
        }
    }
    Ok(names)
}

pub(crate) const DISPATCH_DOC: &str = "docs/agents/dispatch.md";

/// The worker cap `text` declares: the `at most <k> workers` of its one
/// `- **Dispatch cap**` bullet, continuation lines included. No such bullet is
/// no cap. A bullet that states no number, or a second bullet, is an `Err`: a
/// cap that cannot be read is never read as none.
pub(crate) fn parse_worker_cap(text: &str) -> Result<Option<usize>, String> {
    let mut bullets: Vec<String> = Vec::new();
    let mut inside = false;
    for line in text.lines() {
        if line.starts_with("- **Dispatch cap**") {
            bullets.push(line.to_string());
            inside = true;
        } else if inside && line.starts_with([' ', '\t']) {
            if let Some(b) = bullets.last_mut() {
                b.push(' ');
                b.push_str(line.trim());
            }
        } else {
            inside = false;
        }
    }
    let bullet = match bullets.as_slice() {
        [] => return Ok(None),
        [one] => one,
        _ => return Err(format!("{DISPATCH_DOC} has more than one `- **Dispatch cap**` bullet; leave one")),
    };
    let words: Vec<&str> = bullet.split_whitespace().collect();
    words
        .windows(4)
        .find(|w| w[0] == "at" && w[1] == "most" && w[3].starts_with("workers"))
        .and_then(|w| w[2].parse().ok())
        .map(Some)
        .ok_or_else(|| format!("{DISPATCH_DOC}'s `- **Dispatch cap**` bullet states no `at most <k> workers`"))
}

/// The worker cap the repo declares on `origin/<default>`, never the primary
/// checkout's tree. A file that is not there is no cap; a git call that fails
/// is an `Err`.
pub(crate) fn declared_worker_cap(primary: &str, default: &str) -> Result<Option<usize>, String> {
    let rev = format!("origin/{default}");
    let listed = stdout_bounded("git", &["-C", primary, "ls-tree", "--name-only", &rev, "--", DISPATCH_DOC], git_query_timeout())?;
    if listed.trim().is_empty() {
        return Ok(None);
    }
    let text = stdout_bounded("git", &["-C", primary, "show", &format!("{rev}:{DISPATCH_DOC}")], git_query_timeout())?;
    parse_worker_cap(&text)
}

/// The live `claude` and `agy` processes on the box, counted by exact command
/// name (`ps -eo comm=`) as `implement-spec/agents.py`'s counter does (#3083,
/// #3113): another session or an `agy` run outside any run file shows only
/// here. A `ps` that fails or lists nothing, or a listing with no `claude`
/// (this command runs under one, so none means the name did not match), is an
/// `Err`, never zero.
pub(crate) fn agent_processes() -> Result<usize, String> {
    let out = stdout_bounded("ps", &["-eo", "comm="], git_query_timeout())
        .map_err(|e| format!("could not count the agent processes on the box (`ps -eo comm=` failed: {e}), and an unmeasured box is not an empty one"))?;
    let names: Vec<&str> = out.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
    let claudes = names.iter().filter(|n| **n == "claude").count();
    if claudes == 0 {
        return Err(format!(
            "`ps -eo comm=` listed {} processes and none named claude, so the name did not match and the count cannot be trusted",
            names.len()
        ));
    }
    Ok(claudes + names.iter().filter(|n| **n == "agy").count())
}

/// Which cap a new worker of `repo_name` would break, as the refusal to
/// print; `None` when there is room. `procs` is the live claude/agy process
/// count: the session cap takes the larger of it and the run files' workers.
/// `worker_cap` binds a plain dispatch.
pub(crate) fn over_cap(live: &[String], procs: usize, mode: Mode, repo_name: &str, worker_cap: Option<usize>) -> Result<Option<String>, String> {
    let cap = session_cap()?;
    if procs > live.len() && procs >= cap {
        return Ok(Some(format!("{procs} live claude/agy processes, at the cap of {cap}; dispatch again when one exits")));
    }
    if live.len() >= cap {
        return Ok(Some(format!("{} workers are live, at the cap of {cap}; dispatch again when one lands", live.len())));
    }
    if let (Mode::Plain, Some(cap)) = (mode, worker_cap) {
        let workers = live.iter().filter(|n| is_worker_of(n, repo_name)).count();
        if workers >= cap {
            return Ok(Some(format!(
                "{workers} {repo_name} workers are live, at the cap of {cap} that {DISPATCH_DOC} declares; dispatch again when one lands"
            )));
        }
    }
    Ok(None)
}

/// Counts the live workers under the cap lock and says which cap a new one
/// of the checkout at `primary` would break.
pub(crate) fn check_caps(primary: &str, default: &str, mode: Mode) -> Result<(ClaimLock, Option<String>), String> {
    let repo_name = Path::new(primary).file_name().and_then(|f| f.to_str()).unwrap_or("");
    let worker_cap = match mode {
        Mode::Plain => declared_worker_cap(primary, default)?,
        Mode::Spec => None,
    };
    let lock = cap_lock()?;
    let why = over_cap(&run_file_workers()?, agent_processes()?, mode, repo_name, worker_cap)?;
    Ok((lock, why))
}

/// How often `--await-slot` counts again. `LANE_SLOT_POLL_MS` shortens it for
/// tests.
pub(crate) fn slot_poll() -> Duration {
    env_ms_or("LANE_SLOT_POLL_MS", 30_000)
}

/// How long one `--await-slot` waits before it gives up with `AT_CAP_EXIT`, so
/// a box that stays full is said again and again, never waited on in silence.
/// `LANE_SLOT_WAIT_MS` shortens it for tests.
pub(crate) fn slot_wait() -> Duration {
    env_ms_or("LANE_SLOT_WAIT_MS", 30 * 60 * 1000)
}

/// `--await-slot`: return once a dispatch of this repo would pass the caps. It
/// takes no slot, so the dispatch that follows counts again. A count that
/// cannot be taken fails at once; caps still reached after `slot_wait` exit
/// `AT_CAP_EXIT`, naming the one reached.
pub(crate) fn await_slot(repo: &str, mode: Mode) -> Result<(), ExitCode> {
    let primary = worktree::list_timeout(repo, git_query_timeout()).map_err(die)?.primary().to_string();
    let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
    let (wait, started) = (slot_wait(), std::time::Instant::now());
    loop {
        let (lock, why) = check_caps(&primary, &default, mode).map_err(die)?;
        drop(lock);
        let Some(why) = why else { return Ok(()) };
        if started.elapsed() >= wait {
            return Err(die_at_cap(format!("still no room after {}s: {why}", wait.as_secs())));
        }
        std::thread::sleep(slot_poll());
    }
}
