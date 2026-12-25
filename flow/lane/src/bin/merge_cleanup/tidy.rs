
use super::*;

/// The skills repo's locked toolsets: lockfile, the tree its install fills,
/// and the command that installs it. Worktrees link to `node_modules`, so the
/// installer they share fills it: it locks, and updates a tree in place.
const LOCKED_TOOLS: [(&str, &str, &str, &[&str]); 2] = [
    ("uv.lock", ".venv", "uv", &["sync", "--locked"]),
    ("package-lock.json", "node_modules", "python3", &["common/scratch_run.py", "install", ".", "600"]),
];

impl Cleanup {
    /// Other workspaces the guard would clear, with no commits ahead of the
    /// default branch and nothing on disk git does not hold (.scratch evidence
    /// is work; an ignored directory with no file beneath it is not): listed
    /// for the owner, never removed. A folder under `.claude/worktrees` that
    /// git no longer tracks is listed too, marked.
    fn stale_worktrees(&self, repo: &str, listing: &Worktrees) -> Vec<String> {
        let primary = listing.primary();
        let default = default_branch(Path::new(repo));
        let mut base = format!("origin/{default}");
        if !quiet_ok("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/remotes/{base}")]) {
            base = default;
        }
        let mut stale = Vec::new();
        let mut candidates: Vec<(String, bool)> = subdirs(&format!("{primary}/.claude/worktrees")).into_iter().map(|e| (e, false)).collect();
        if let Some(agy_root) = resolved_under(&agy_worktrees_root(&self.home)) {
            for w in listing.linked() {
                if Path::new(&w.path).is_dir() && resolved_under(&w.path).is_some_and(|here| in_tree(&here, &agy_root)) {
                    candidates.push((w.path.clone(), true));
                }
            }
        }
        for (e, is_agy) in candidates {
            if self.removal_targets.contains(&e) {
                continue;
            }
            let mark = if !is_worktree_root(&e) {
                if !is_agy && holds_only_worktrees(&e) {
                    continue;
                }
                " (not a git worktree)"
            } else {
                if quiet_stdout("git", &["-C", &e, "rev-list", "--count", &format!("{base}..HEAD")]).as_deref() != Some("0") {
                    continue;
                }
                if !WorktreeFiles::read(&e, primary).is_some_and(|f| !f.is_dirty() && f.caches.is_empty()) {
                    continue;
                }
                ""
            };
            if self.occupancy(&e).is_clear() {
                stale.push(format!("{e}{mark}"));
            }
        }
        stale
    }

    /// `repos` pairs each repo with its worktree listing; a repo git could not
    /// list is the caller's to skip.
    pub(super) fn report_stale(&self, repos: &[(&str, &Worktrees)]) {
        if quiet() {
            return;
        }
        let list: Vec<String> = repos.iter().flat_map(|(r, listing)| self.stale_worktrees(r, listing)).collect();
        if list.is_empty() {
            return;
        }
        safe_println!();
        safe_println!("stale, not removed:");
        for e in list {
            safe_println!("  {e}");
        }
    }

    /// Step 6: pull, then bring what the skills repo installs from its own
    /// tree up to the tip. Each of those reads its own record, so one having
    /// nothing to do never skips the next.
    pub(super) fn fast_forward_and_rebuild(&self, primary: &str, default: &str) {
        self.chatter_step(&format!("fast-forwarding {default} in {primary}"), "git", &["-C", primary, "pull", "--ff-only", "--quiet"]);
        if self.dry || !Path::new(&format!("{primary}/flow/lane-install.sh")).is_file() {
            return;
        }
        self.rebuild_lane(primary);
        self.install_locked_tools(primary);
    }

    /// Compared against the copy the last successful install left, never
    /// against what this run's pull moved: a lockfile can arrive by a plain
    /// pull or a direct push. One lock covers the compare and the install, so
    /// a second run waits and then reads the first one's record.
    fn install_locked_tools(&self, primary: &str) {
        let state = format!("{}/.local/state/lane", self.home);
        let lock = std::fs::create_dir_all(&state).and_then(|()| {
            let f = std::fs::OpenOptions::new().create(true).truncate(false).write(true).open(format!("{state}/tools-install.lock"))?;
            // Said even under --quiet: the holder can be an install minutes
            // long, and silence reads as a hang.
            if let Err(e) = f.try_lock() {
                if matches!(e, std::fs::TryLockError::WouldBlock) {
                    safe_println!("waiting for another run's install to finish");
                }
                f.lock()?;
            }
            Ok(f)
        });
        let _held = match lock {
            Ok(f) => f,
            Err(e) => {
                eprintln!("merge-cleanup: installing no locked tools, could not lock {state}/tools-install.lock: {e}");
                return;
            }
        };
        for (lockfile, tree, program, args) in LOCKED_TOOLS {
            let wanted = match std::fs::read(format!("{primary}/{lockfile}")) {
                Ok(bytes) => bytes,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Err(e) => {
                    eprintln!("merge-cleanup: could not read {primary}/{lockfile}: {e}");
                    continue;
                }
            };
            let record = format!("{primary}/{tree}/.installed-{lockfile}");
            let why = match std::fs::read(&record) {
                Ok(installed) if installed == wanted => continue,
                Ok(_) => format!("{lockfile} changed since the last install"),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => format!("{tree} records no install of {lockfile}"),
                Err(e) => format!("could not read {record}: {e}"),
            };
            // Dropped before the install: one that fails partway leaves a
            // tree the old record no longer describes.
            if let Err(e) = std::fs::remove_file(&record)
                && e.kind() != std::io::ErrorKind::NotFound
            {
                eprintln!("merge-cleanup: not installing {lockfile}, could not drop {record}: {e}");
                continue;
            }
            let command = format!("{program} {}", args.join(" "));
            safe_println!("{why}: running {command} in {primary}");
            let bound = env_ms_or("LANE_INSTALL_TIMEOUT_MS", 600_000);
            let failure = match lane::runner::run_in_timeout(Some(Path::new(primary)), program, args, bound) {
                Ok(out) if out.success => {
                    if let Err(e) = std::fs::write(&record, &wanted) {
                        eprintln!("merge-cleanup: {command} succeeded but {record} could not be written, so the next run installs again: {e}");
                    }
                    continue;
                }
                Ok(out) => out.combined,
                Err(e) => e.to_string(),
            };
            eprintln!("merge-cleanup: {command} failed, the next run retries:");
            eprintln!("{failure}");
        }
    }

    /// Rebuilds the lane binaries when flow/lane moved past the build.
    /// Compares against the sha `flow/lane-install.sh` recorded, not this
    /// run's pre-pull HEAD: a pull elsewhere can already have landed the tip.
    /// A missing record is untrusted, so it rebuilds once.
    fn rebuild_lane(&self, primary: &str) {
        let new_head = quiet_stdout("git", &["-C", primary, "rev-parse", "HEAD"]).unwrap_or_default();
        if new_head.is_empty() {
            return;
        }
        let install = format!("{primary}/flow/lane-install.sh");
        let build_sha_file = format!("{}/.local/state/lane/build-sha", self.home);
        let recorded = std::fs::read_to_string(&build_sha_file).ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
        if let Some(baseline) = &recorded {
            if quiet_ok("git", &["-C", primary, "diff", "--quiet", baseline, &new_head, "--", "flow/lane"]) {
                return;
            }
        }
        let why = if recorded.is_some() { "flow/lane changed" } else { "no recorded build sha" };
        safe_println!("{why}: rebuilding the lane binaries");
        let failure = match lane::runner::run("bash", &[&install]) {
            Ok(out) if out.success => return,
            Ok(out) => out.combined,
            Err(e) => e.to_string(),
        };
        eprintln!("merge-cleanup: lane rebuild failed, keeping the installed binaries:");
        eprintln!("{failure}");
    }
}

fn is_worktree_root(dir: &str) -> bool {
    quiet_stdout("git", &["-C", dir, "rev-parse", "--show-toplevel"]).as_deref() == Some(dir)
}

fn holds_only_worktrees(dir: &str) -> bool {
    let Ok(entries) = std::fs::read_dir(dir) else { return false };
    let mut any = false;
    for e in entries {
        let Ok(e) = e else { return false };
        if !is_worktree_root(&e.path().display().to_string()) {
            return false;
        }
        any = true;
    }
    any
}

/// Runs a step's command with its output passed through; under `--quiet`
/// stdout is dropped and stderr, where a failure is reported, still passes.
/// Bounded with headroom for a large tree or slow remote, not an expected
/// latency: past it the step is killed, says so, and counts as failed.
pub(super) fn run_status(program: &str, args: &[&str]) -> bool {
    status_bounded(program, args, quiet(), env_ms_or("LANE_STEP_TIMEOUT_MS", 300_000)).unwrap_or_else(|e| {
        eprintln!("merge-cleanup: {e}");
        false
    })
}

/// The non-hidden directories in `dir`, sorted, as paths. A missing `dir`
/// yields nothing.
pub(super) fn subdirs(dir: &str) -> Vec<String> {
    let Ok(entries) = std::fs::read_dir(dir) else { return Vec::new() };
    let mut names: Vec<String> = entries
        .filter_map(Result::ok)
        .filter(|e| std::fs::metadata(e.path()).is_ok_and(|m| m.is_dir()))
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| !n.starts_with('.'))
        .collect();
    names.sort();
    names.into_iter().map(|n| format!("{dir}/{n}")).collect()
}
