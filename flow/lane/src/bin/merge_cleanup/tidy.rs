//! What runs around a removal: stale worktrees, herdr workspaces, the
//! fast-forward, the locked tools and the lane rebuild.

use super::*;

/// The skills repo's locked toolsets: lockfile, the tree its install fills,
/// and the command that installs it.
const LOCKED_TOOLS: [(&str, &str, &str, &[&str]); 2] =
    [("uv.lock", ".venv", "uv", &["sync", "--locked"]), ("package-lock.json", "node_modules", "npm", &["ci"])];

impl Cleanup {
    /// Other workspaces under `<repo>/.claude/worktrees` (and `agy` worktrees
    /// under `~/.gemini/antigravity-cli/worktrees` registered for this repo)
    /// that the guard would clear, no commits ahead of the default branch and
    /// nothing on disk git does not hold (ignored files and caches included —
    /// .scratch evidence is work too; an ignored directory with no file beneath
    /// it is not, so a sibling holding only one is listed here):
    /// listed for the owner, never removed. A folder under `.claude/worktrees`
    /// that git no longer tracks as a worktree is listed too, marked. This run's
    /// removal targets are not "other".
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
                // A directory holding nothing but worktrees is their
                // parent, not a leftover.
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

    /// herdr keeps its own workspace record per checkout. Once the checkout
    /// is gone, close the herdr workspace whose path matched, so herdr does
    /// not keep panes open on deleted directories. It closes every pane
    /// there, the one this runs in included, so this runs once, after
    /// everything else.
    pub(super) fn close_removed_herdr_workspaces(&self) {
        for wt in &self.removed_worktrees {
            if !on_path("herdr") {
                skip("the herdr workspace close", "herdr is not on PATH");
                continue;
            }
            let ids = herdr::workspaces_at(&quiet_stdout("herdr", &["workspace", "list"]).unwrap_or_default(), wt);
            if ids.is_empty() {
                skip("the herdr workspace close", &format!("no herdr workspace at {wt}"));
                continue;
            }
            for id in ids {
                self.step(&format!("closing herdr workspace {id}"), "herdr", &["workspace", "close", &id]);
            }
        }
    }

    /// Step 6: pull, then bring what the skills repo installs from its own
    /// tree up to the tip. Each of those reads its own record, so one having
    /// nothing to do never skips the next.
    pub(super) fn fast_forward_and_rebuild(&self, primary: &str, default: &str) {
        self.chatter_step(&format!("fast-forwarding {default} in {primary}"), "git", &["-C", primary, "pull", "--ff-only", "--quiet"]);
        // A dry run never pulls, so HEAD does not move; nothing past here can
        // fire without a real pull having happened first.
        if self.dry || !Path::new(&format!("{primary}/flow/lane-install.sh")).is_file() {
            return;
        }
        self.rebuild_lane(primary);
        self.install_locked_tools(primary);
    }

    /// Install each of `LOCKED_TOOLS` whose lockfile differs from the copy
    /// its last successful install left in its tree. Never judged by what
    /// this run's pull moved: a lockfile can arrive by a plain pull or a
    /// direct push. One lock covers the compare and the install, so a second
    /// run waits and then reads the first one's record.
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

    /// Rebuild the lane binaries when flow/lane moved past the build.
    /// Compare against a recorded build sha, not this run's own pre-pull
    /// HEAD — a pull elsewhere can already have landed the tip before this
    /// run starts. `flow/lane-install.sh` records the sha it installed from
    /// on every successful install, run by hand or from here, so a missing
    /// record is untrusted rather than a fallback to this run's own HEAD:
    /// it rebuilds once regardless of whether this run's pull moved
    /// anything, the same failure shape the old old_head/new_head check
    /// missed.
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

/// `dir` holds at least one entry, and every entry is a worktree's top.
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

/// A step's command with its output passed through, but under `--quiet`
/// its stdout is dropped: its stderr, where a failure is reported, still
/// passes through. Bounded: a step is a `git` or `gh` mutation, a worktree
/// removal or a push among them, so the bound is generous headroom for a
/// large tree or a slow remote, not an expected latency. Past it the step
/// is killed, says so, and counts as failed.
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
