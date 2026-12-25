
use super::*;

pub(super) struct Occupancy {
    /// Clumps `RunClump::is_live` holds here, as "run <id> clump #<n>".
    pub(super) run_live: Vec<String>,
    /// Why the run files could not be read. A subagent there may be working:
    /// never read as "no subagent".
    pub(super) run_unread: Option<String>,
}

impl Occupancy {
    /// What a removal would be refused over, worded as `guard_live` words it.
    /// Empty means the guard would clear the worktree.
    pub(super) fn live_items(&self) -> Vec<String> {
        if !self.run_live.is_empty() {
            return self.run_live.clone();
        }
        if let Some(why) = &self.run_unread {
            return vec![why.clone()];
        }
        Vec::new()
    }

    /// Nothing the guard would refuse on.
    pub(super) fn is_clear(&self) -> bool {
        self.live_items().is_empty()
    }
}

fn refuse_live(wt: &str, items: &[String], suffix: &str) {
    eprintln!("merge-cleanup: refusing to remove {wt} — a live session is in it: {}{suffix}", items.join(", "));
}

impl Cleanup {
    /// `--dry-run`'s blocker lines, through the same reads the guards make.
    /// Printed ahead of the merged check, so a worker can name them at PR-up
    /// while the branch is unmerged; `blockers: none` is printed so a silent
    /// run is never read as clean.
    pub(super) fn report_blockers(&self, repo: &str, listing: Result<&Worktrees, &String>, b: &str) {
        let mut lines = Vec::new();
        let held = match listing {
            Ok(w) => w.linked_holding(b).map(|wt| (wt, w.primary())),
            Err(e) => {
                lines.push(format!("unreadable {e}"));
                None
            }
        };
        let unheld = if held.is_none() { format!(" (no linked worktree holds {b})") } else { String::new() };
        if let Some((wt, primary)) = held {
            match WorktreeFiles::read(wt, primary) {
                None => lines.push("unreadable git status failed".to_string()),
                Some(mut files) => {
                    let landed = self.is_merged(repo, b).is_some();
                    files.drop_scratch();
                    if self.keep_e2e && files.nested.is_empty() {
                        files.ignored.retain(|f| e2e_rest(f).is_none());
                    }
                    let (ignored, scratch) = (files.ignored.clone(), if landed { Vec::new() } else { files.scratch.clone() });
                    let scratch_count = scratch.len();
                    let scratch = collapse_nested_worktrees(wt, &scratch);
                    for (kind, names, count) in [
                        (DirtyKind::Modified, files.modified.clone(), files.modified.len()),
                        (DirtyKind::Untracked, files.untracked.clone(), files.untracked.len()),
                        (DirtyKind::Ignored, ignored.clone(), ignored.len()),
                        (DirtyKind::Scratch, scratch, scratch_count),
                    ] {
                        if !names.is_empty() {
                            lines.push(format!("{} {count} file(s): {}", kind.label(), names_shown(kind, &names)));
                        }
                    }
                }
            }
            let live = self.occupancy(wt).live_items();
            if !live.is_empty() {
                lines.push(format!("live-session {}", live.join(", ")));
            }
        }
        if lines.is_empty() {
            safe_println!("blockers: none{unheld}");
        }
        for l in lines {
            safe_println!("blocker: {l}");
        }
    }

    /// Classified once for both the guard and the stale report, so a worktree
    /// is listed as stale exactly when the guard would clear it. The source is
    /// the run file: a subagent has no process of its own to look for.
    pub(super) fn occupancy(&self, wt: &str) -> Occupancy {
        let (run_live, run_unread) = match runs::clump_holding(&self.home, wt) {
            Ok(clump) => (clump.filter(runs::RunClump::is_live).map(|c| vec![c.name()]).unwrap_or_default(), None),
            Err(why) => (Vec::new(), Some(why)),
        };
        Occupancy { run_live, run_unread }
    }

    /// The lock guard, for `--unlock-agent`: `Some(true)` when `wt` is
    /// locked by that agent, so the lock may be lifted once every other guard
    /// has passed; any other lock refuses. Without the flag git's own refusal
    /// of a locked worktree stands.
    pub(super) fn guard_lock(&self, wt: &str, listing: &Worktrees) -> Option<bool> {
        let Some(id) = &self.unlock_agent else {
            return Some(false);
        };
        let Some(reason) = listing.linked().iter().find(|w| w.path == wt).and_then(|w| w.lock.as_deref()) else {
            return Some(false);
        };
        // Claude Code's reason: `claude agent agent-<id> (pid ...)`.
        let holder = reason.strip_prefix("claude agent agent-").and_then(|r| r.split_whitespace().next());
        if holder == Some(id.as_str()) {
            return Some(true);
        }
        eprintln!("merge-cleanup: refusing to remove {wt} — it is locked and the lock does not name agent {id} (lock reason: {reason:?}); left locked");
        None
    }

    /// `false` refuses: a subagent the run file shows working, or run files
    /// that cannot be read.
    pub(super) fn guard_live(&self, wt: &str) -> bool {
        let occupancy = self.occupancy(wt);
        if !occupancy.run_live.is_empty() {
            refuse_live(wt, &occupancy.run_live, " (the run file shows it working: no PR up recorded)");
            return false;
        }
        if let Some(why) = &occupancy.run_unread {
            eprintln!("merge-cleanup: refusing to remove {wt} — {why}");
            return false;
        }
        true
    }

    /// The guards' read, taken again with no step between it and the forced
    /// removal, since `--force` also turns off git's own last dirty-worktree
    /// check. Anything that appeared after the guards passed refuses, named as
    /// the guards name it. The window between this read and git's removal is
    /// not zero; only dropping `--force` would close it, and that was ruled
    /// out.
    pub(super) fn recheck(&self, wt: &str, primary: &str, approved: &mut WorktreeFiles, landed: bool) -> bool {
        const LATE: &str = " (appeared after the guards passed)";
        let Some(mut now) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there{LATE}");
            return false;
        };
        if landed {
            now.drop_scratch();
            let new: Vec<String> = now.scratch.iter().filter(|f| !approved.scratch.contains(f)).cloned().collect();
            approved.scratch.extend(new);
        }
        let late = now.since(approved);
        if late.is_dirty() {
            eprintln!("merge-cleanup: refusing to remove {wt} — {}{LATE}", late.dirty_text());
            return false;
        }
        let live = self.occupancy(wt).live_items();
        if !live.is_empty() {
            refuse_live(wt, &live, LATE);
            return false;
        }
        true
    }

    /// The uncommitted-files guard. `git worktree remove --force` discards
    /// everything git does not hold, so modified, untracked or ignored files
    /// refuse unless --discard, bar a `landed` branch's `.scratch/`, which
    /// moves into `scratch`. Caches (`is_cache`) never refuse; they print as
    /// "cache file(s)", distinct from the "ignored file(s)" refusal.
    ///
    /// An ignored directory a walk proves file-free is exempt; an unreadable
    /// one refuses. Ruled so because agents are denied --discard: each refusal
    /// cost one of Chris's hands, and `e2e-artifacts/`, recreated by every
    /// `npm test`, cost six in a row.
    ///
    /// `None` refuses. Otherwise what it read, which `recheck` compares
    /// against. The caller names the empty ignored directories after the
    /// removal, since the ruling asks for a full account of what cleanup
    /// touched: a line printed here, before `guard_live`, would announce a
    /// removal a live session then refuses.
    pub(super) fn guard_files(&self, wt: &str, primary: &str, landed: bool) -> Option<WorktreeFiles> {
        let Some(mut files) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there");
            return None;
        };
        if landed {
            files.drop_scratch();
        }
        if self.keep_e2e && !self.plan_keep(wt, primary, &mut files) {
            return None;
        }
        if files.is_dirty() {
            if !self.discard {
                eprintln!("merge-cleanup: refusing to remove {wt} — {} (--discard overrides){}", files.dirty_text(), files.declare_hint());
                return None;
            }
            safe_println!("--discard: {wt} — {}", files.discarded_text());
        }
        let would = if self.dry { "would discard" } else { "discarding" };
        for (kind, names) in [("cache", &files.caches), ("declared-discardable", &files.declared)] {
            if !names.is_empty() {
                safe_println!("{would} {} {kind} file(s) in {wt}: {}", names.len(), first_names(names));
            }
        }
        Some(files)
    }
}
