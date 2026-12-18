//! Session, spec-run and worker caps, launch slots and `--await-slot`.

use super::*;

/// How many spec runs the box may hold before a new `--spec` dispatch
/// refuses. Each is an opus session that fans out its own workers; 23 at once
/// took load to 59 on 32 cores (#1904).
pub(crate) const SPEC_RUN_CAP: usize = 8;

/// How many implement sessions, spec runs and workers of any mode alike, the
/// box may hold: the session cap (#2152, `implement/references/pr.md` § The PR).
/// `IMPLEMENT_SESSION_CAP` overrides it for tests.
pub(crate) const SESSION_CAP: usize = 28;

pub(crate) fn session_cap() -> Result<usize, String> {
    match env::var("IMPLEMENT_SESSION_CAP") {
        Err(env::VarError::NotPresent) => Ok(SESSION_CAP),
        Ok(v) => v.parse().map_err(|_| format!("IMPLEMENT_SESSION_CAP is not a number: '{v}'")),
        Err(e) => Err(format!("IMPLEMENT_SESSION_CAP cannot be read: {e}")),
    }
}

/// What a herdr agent name says it is: an implement session is a spec run,
/// `<repo>-spec-<n>`, or a worker, `<repo>-<n>`, as this command names them.
#[derive(PartialEq)]
pub(crate) enum Session {
    SpecRun,
    Worker,
}

pub(crate) fn session_kind(name: &str) -> Option<Session> {
    let (head, n) = name.rsplit_once('-')?;
    if head.is_empty() || n.is_empty() || !n.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Some(if head.ends_with("-spec") { Session::SpecRun } else { Session::Worker })
}

/// The herdr agent name made of the checkout named `repo_name` and `suffix`
/// (`-<n>` or `-spec-<n>`): the repo's name is cut so the whole fits herdr's
/// 32 characters.
pub(crate) fn agent_name(repo_name: &str, suffix: &str) -> String {
    let cut = 32usize.saturating_sub(suffix.len());
    let repo_part: String = repo_name.chars().take(cut).collect();
    format!("{repo_part}{suffix}")
}

/// Whether `name` is an implement worker of the checkout named `repo_name`:
/// exactly the name this command gives ticket `<n>` there, so never a spec
/// run's `-spec-<n>`.
pub(crate) fn is_worker_of(name: &str, repo_name: &str) -> bool {
    session_kind(name).is_some() && name.rsplit_once('-').is_some_and(|(_, n)| agent_name(repo_name, &format!("-{n}")) == name)
}

/// Where a dispatch that passed the caps holds its slot until its herdr agent
/// exists: one file per agent name, `flock`ed by the dispatch, so a dispatch
/// that dies frees the slot by dying.
pub(crate) fn slot_dir() -> PathBuf {
    PathBuf::from(env::var("HOME").unwrap_or_default()).join(".implement-dispatch-slots")
}

/// The lock over counting the live sessions and taking a slot, box-wide: two
/// dispatches never both count the same free slot.
pub(crate) fn cap_lock() -> Result<ClaimLock, String> {
    let path = format!("{}/.implement-dispatch-cap.lock", env::var("HOME").unwrap_or_default());
    ClaimLock::acquire(&path, &format!("pid {} counting sessions", std::process::id()))
}

/// The agent names of the dispatches that hold a slot now. A file nobody
/// locks is a dead dispatch's, and is removed. Anything that cannot be read
/// is an `Err`, never an empty set. Call under `cap_lock`.
pub(crate) fn held_slots() -> Result<Vec<String>, String> {
    let dir = slot_dir();
    let cannot = |e: std::io::Error| format!("{} cannot be read, so the dispatches in flight cannot be counted: {e}", dir.display());
    let entries = match std::fs::read_dir(&dir) {
        Ok(e) => e,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(cannot(e)),
    };
    let mut held = Vec::new();
    for entry in entries {
        let path = entry.map_err(cannot)?.path();
        let file = match std::fs::File::open(&path) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            Err(e) => return Err(cannot(e)),
        };
        match file.try_lock() {
            Ok(()) => {
                let _ = std::fs::remove_file(&path);
            }
            Err(std::fs::TryLockError::WouldBlock) => held.extend(path.file_name().map(|n| n.to_string_lossy().into_owned())),
            Err(std::fs::TryLockError::Error(e)) => return Err(cannot(e)),
        }
    }
    Ok(held)
}

/// The run files' unsettled subagent clumps as the worker names they count
/// under: the name this command gives the clump's lowest ticket in the run's
/// repo. A subagent is no herdr agent, so its run file is the only place it
/// shows; a pane clump is left to its herdr agent, which counts while its pane
/// is up, so a pane clump long abandoned in an old run file counts nothing
/// (#2583). A clump with no `kind` (a run file older than the field) is a
/// subagent when its workspace is `agent-<its agent>`, as `run_schema.py`
/// reads it. A clump is settled once it has landed or closed.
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

/// The names of the implement sessions on the box: every herdr agent of a
/// fresh `agent list` that is one and is not `done`, every unsettled subagent
/// clump of the run files, plus every slot held by a dispatch whose agent is
/// not up yet. An idle one still counts: it sits idle while its slices or its
/// reviewers run. A listing that fails, or a run file that cannot be read, is
/// an `Err`, never zero. The slots are read first, so a dispatch that finishes
/// in between shows in one or the other.
pub(crate) fn live_sessions() -> Result<Vec<String>, String> {
    let mut names = held_slots()?;
    for n in run_file_workers()? {
        if session_kind(&n).is_some() && !names.contains(&n) {
            names.push(n);
        }
    }
    let out = quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_QUERY_TIMEOUT)
        .ok_or("herdr agent list failed or timed out, so the live implement sessions cannot be counted")?;
    let agents = herdr::parse_agents(&out).ok_or("herdr agent list gave output of an unexpected shape, so the live implement sessions cannot be counted")?;
    for a in agents.iter().filter(|a| a.status() != "done") {
        if session_kind(a.name()).is_some() && !names.iter().any(|n| n == a.name()) {
            names.push(a.name().to_string());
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

/// Which cap a new session of `repo_name` would break, as the refusal to
/// print; `None` when there is room. The spec-run cap binds a spec run,
/// `worker_cap` a worker.
pub(crate) fn over_cap(live: &[String], mode: Mode, repo_name: &str, worker_cap: Option<usize>) -> Result<Option<String>, String> {
    let specs = live.iter().filter(|a| session_kind(a) == Some(Session::SpecRun)).count();
    if matches!(mode, Mode::Spec { .. }) && specs >= SPEC_RUN_CAP {
        return Ok(Some(format!("{specs} spec runs are live, at the cap of {SPEC_RUN_CAP}; dispatch again when one lands")));
    }
    let cap = session_cap()?;
    if live.len() >= cap {
        return Ok(Some(format!("{} implement sessions are live, at the cap of {cap}; dispatch again when one lands", live.len())));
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

/// Counts the live sessions under the cap lock and says which cap a new
/// session of the checkout at `primary` would break. The lock comes back with
/// the answer, so a caller takes its slot before another dispatch counts.
pub(crate) fn check_caps(primary: &str, default: &str, mode: Mode) -> Result<(ClaimLock, Option<String>), String> {
    let repo_name = Path::new(primary).file_name().and_then(|f| f.to_str()).unwrap_or("");
    let worker_cap = match mode {
        Mode::Plain => declared_worker_cap(primary, default)?,
        Mode::Spec { .. } => None,
    };
    let lock = cap_lock()?;
    let why = over_cap(&live_sessions()?, mode, repo_name, worker_cap)?;
    Ok((lock, why))
}

/// A held slot file, removed when this value drops.
pub(crate) struct Slot {
    pub(crate) path: PathBuf,
    pub(crate) _file: std::fs::File,
}

impl Drop for Slot {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.path);
    }
}

pub(crate) fn take_slot(agent: &str) -> Result<Slot, String> {
    let dir = slot_dir();
    std::fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let path = dir.join(agent);
    let file = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(&path)
        .map_err(|e| format!("cannot open the slot file {}: {e}", path.display()))?;
    file.try_lock().map_err(|e| format!("cannot hold the slot file {}: {e}", path.display()))?;
    Ok(Slot { path, _file: file })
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
