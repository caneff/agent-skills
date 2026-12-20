//! Who and what is in a worktree: a subagent the run file shows working,
//! locks and files, and the recheck before a removal.

use super::*;

pub(super) struct Occupancy {
    /// A subagent worker the run file still shows working: its clump is
    /// unsettled and has no "PR up" on record, as "run <id> clump #<n>".
    pub(super) run_live: Vec<String>,
    /// The run files could not be read, so a subagent there may be working:
    /// why, naming the file. Never read as "no subagent".
    pub(super) run_unread: Option<String>,
}

impl Occupancy {
    /// What a removal would be refused over, named the way `guard_live`
    /// names it: the subagent the run file shows working, else the run files
    /// that could not be read. Empty means the guard would clear the
    /// worktree.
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
    /// `--dry-run`'s blocker lines: everything that would stop `b`'s
    /// workspace being removed, by category, through the same reads the
    /// guards make. Printed ahead of the merged check, so a worker can name
    /// them at PR-up while the branch is unmerged; `blockers: none` when
    /// there are none, so a run that printed nothing is never read as a
    /// clean one.
    pub(super) fn report_blockers(&self, repo: &str, listing: Result<&Worktrees, &String>, b: &str) {
        let mut lines = Vec::new();
        // A listing git could not produce is a blocker, not "no workspace".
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
                    // A landed branch's scratch is discarded, not a blocker.
                    let landed = self.is_merged(repo, b).is_some();
                    files.drop_scratch();
                    if self.keep_e2e && files.nested.is_empty() {
                        files.ignored.retain(|f| e2e_rest(f).is_none());
                    }
                    let (ignored, scratch) = (files.ignored.clone(), if landed { Vec::new() } else { files.scratch.clone() });
                    // Names are shown as the refusal shows them
                    // (`names_shown`). A scratch
                    // tree can hold thousands of files: the count stays the
                    // file count, the names collapse nested worktrees.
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

    /// What is alive in `wt`, classified once for both the guard and the
    /// stale report, so a worktree is listed as stale exactly when the guard
    /// would clear it. The source is the run file: a subagent has no process
    /// of its own to look for.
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

    /// The live-worker guard: a subagent the run file shows working, or run
    /// files that cannot be read, refuses. `false` refuses.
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
    /// removal, since `--force` also turns off git's own last
    /// dirty-worktree check. Anything that appeared after the guards passed
    /// refuses the way the guards do, named — a modified, untracked or
    /// non-cache ignored file (`--discard` covered only what `guard_files`
    /// reported), or a live session. An ignored directory whose walk now
    /// fails reads as a new ignored entry, so it refuses here as it does
    /// there. The window between this read and git's removal is not zero;
    /// only dropping `--force` would close it, and that was ruled out.
    pub(super) fn recheck(&self, wt: &str, primary: &str, approved: &mut WorktreeFiles, landed: bool) -> bool {
        const LATE: &str = " (appeared after the guards passed)";
        let Some(mut now) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there{LATE}");
            return false;
        };
        if landed {
            // A file that appeared since the guards is discarded too, and
            // named with the rest.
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
    /// everything git does not hold, so modified, untracked or ignored
    /// files refuse the removal unless --discard — `.scratch/` included,
    /// except on a `landed` branch, whose scratch is moved aside into
    /// `scratch` (#1699) and goes without asking.
    /// Caches (`is_cache`) never refuse; their count and first names are
    /// printed as "cache file(s)", since they go too — a label distinct
    /// from the non-cache "ignored file(s)" refusal above, so a name
    /// approved for loss in one line is never misread as belonging to the
    /// other's.
    ///
    /// An ignored directory holding no file anywhere beneath it is not among
    /// them. An earlier ruling went the other way, and its reasoning was
    /// deny-by-default carried to its end: git reports an ignored directory
    /// as one entry whether or not it has contents, a process can fill it
    /// between this read and the removal, an empty directory can itself be
    /// intentional, and a caller who really means it has --discard. What
    /// beat that was not a preference but a cost nobody had counted: agents
    /// are denied --discard, so every such refusal spends one of Chris's
    /// hands, and `e2e-artifacts/` — recreated by every `npm test` run —
    /// spent six in a row. A guard that cries wolf on the case with nothing
    /// to lose is not stricter, it is noisier, and the noise is paid for in
    /// the attention the real refusals need. So the posture is narrowed,
    /// not abandoned: only a directory proved file-free by a walk is
    /// exempt, an unreadable one still refuses, and everything the earlier
    /// ruling worried about for a directory with contents still holds.
    ///
    /// `None` refuses. Otherwise what it read, which is what it approved:
    /// `recheck` compares against it, and its empty ignored directories are
    /// for the caller to name once the removal has actually happened, as it
    /// does the scratch: the ruling
    /// asks that the output stay a full account of what cleanup touched, and
    /// this guard runs before `guard_live`, so a line printed here would
    /// announce a removal that a live session then goes on to refuse.
    pub(super) fn guard_files(&self, wt: &str, primary: &str, landed: bool) -> Option<WorktreeFiles> {
        let Some(mut files) = WorktreeFiles::read(wt, primary) else {
            eprintln!("merge-cleanup: refusing to remove {wt} — git status failed there");
            return None;
        };
        // Judged apart: a landed branch's scratch goes unasked, and is named
        // by the caller once the removal has happened.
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
