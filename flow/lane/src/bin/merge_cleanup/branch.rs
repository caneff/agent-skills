
use super::*;
use runs::{RunClump, clump_holding};

impl Cleanup {
    /// `-d` first: it succeeds on a real merge. A squash merge leaves the
    /// branch unmerged in git's eyes, so fall back to `-D`: step 2 has already
    /// proved the merge.
    fn delete_local(&self, path: &str, b: &str) -> bool {
        if self.dry {
            safe_println!("would delete local branch {b}");
            return true;
        }
        // The tip goes under refs/deleted first, so a wrong verdict is undone
        // with `git branch`; a ref, so the objects outlive reflog expiry and
        // gc. Keyed by short sha: refs/deleted/foo would block a later
        // refs/deleted/foo/bar, and a second delete of the name would
        // overwrite the first record.
        let short = quiet_stdout("git", &["-C", path, "rev-parse", "--short", &format!("refs/heads/{b}")]).unwrap_or_default();
        let record = format!("refs/deleted/{b}@{short}");
        let failure = match lane::runner::run("git", &["-C", path, "update-ref", &record, &format!("refs/heads/{b}")]) {
            Ok(out) if out.success => None,
            Ok(out) => Some(out.combined),
            Err(e) => Some(e.to_string()),
        };
        if let Some(why) = failure {
            eprintln!("merge-cleanup: could not record the tip of {b} at {record}, so it was not deleted: {why}");
            return false;
        }
        safe_println!("recorded the tip of {b} at {record} (git branch {b} {record} restores it)");
        let deleted = if quiet() { quiet_ok("git", &["-C", path, "branch", "-d", b]) } else { quiet_stderr_ok("git", &["-C", path, "branch", "-d", b]) };
        if deleted {
            safe_println!("deleted local branch {b}");
            return true;
        }
        safe_println!("deleting local branch {b} with -D (the squash merge left it unmerged)");
        run_status("git", &["-C", path, "branch", "-D", b])
    }

    /// Steps 3-8 for one branch, from the caller's one `git worktree list`
    /// read. `false` means the branch and worktree are still there.
    pub(super) fn cleanup_branch(&mut self, path: &str, b: &str, listing: &Worktrees) -> bool {
        // Reset here, not by each caller: the sweep does several branches and
        // must not read a previous branch's failure onto this one.
        self.claim_clear_failed = false;
        self.remote_delete_failed = false;
        let primary = listing.primary();
        let default = default_branch(Path::new(path));
        if b == default {
            eprintln!("merge-cleanup: refusing to delete the default branch {b}");
            return false;
        }
        // Kept for step 7, which needs the landing's PR after the branch, and
        // the tip it was matched on, are gone.
        let merged = if self.force {
            safe_println!("--force: skipping the merged check for {b}");
            None
        } else {
            match self.is_merged(path, b) {
                None => match self.moot_without_commits(path, b) {
                    Some(why) => {
                        safe_println!("{why}: deleting it unasked");
                        None
                    }
                    None => {
                        eprintln!("merge-cleanup: {b} is not merged — nothing cleaned up (--force overrides)");
                        return false;
                    }
                },
                Some(m) => Some(m),
            }
        };

        // A subagent's own branch goes with its worktree. Judged before
        // anything is touched, so a refusal leaves everything in place.
        let mut extra_branches: Vec<String> = Vec::new();
        if let Some(a) = self.unlock_agent.as_ref().map(|id| format!("worktree-agent-{id}")).filter(|a| {
            quiet_ok("git", &["-C", path, "show-ref", "-q", "--verify", &format!("refs/heads/{a}")])
        }) {
            if !branch_holds_nothing_not_on_base(path, &default, b, &a) {
                return false;
            }
            extra_branches.push(a);
        }
        let mut clump: Option<RunClump> = None;

        // Step 3, the workspace. A linked worktree holding the branch makes
        // `git branch -d` fail with "used by worktree", so it goes first.
        if let Some(wt) = listing.linked_holding(b).map(str::to_string) {
            // A run file that cannot be read may hold a live subagent here:
            // refused before anything is touched.
            clump = match clump_holding(&self.home, &wt) {
                Ok(c) => c,
                Err(why) => {
                    eprintln!("merge-cleanup: refusing to remove {wt} — {why}; nothing cleaned up");
                    return false;
                }
            };
            if let Some(sb) = clump.as_ref().and_then(RunClump::subagent_branch)
                && sb != b
                && sb != default
                && quiet_ok("git", &["-C", path, "show-ref", "-q", "--verify", &format!("refs/heads/{sb}")])
            {
                if !branch_holds_nothing_not_on_base(path, &default, b, sb) {
                    return false;
                }
                if !extra_branches.iter().any(|e| e == sb) {
                    extra_branches.push(sb.to_string());
                }
            }
            let Some(mut approved) = self.guard_files(&wt, primary, merged.is_some()) else {
                return false;
            };
            let Some(unlock) = self.guard_lock(&wt, listing) else {
                return false;
            };
            if !self.guard_live(&wt) {
                return false;
            }
            self.removal_targets.push(wt.clone());
            #[cfg(debug_assertions)]
            if let Some(cmd) = env::var_os("MERGE_CLEANUP_AFTER_GUARDS") {
                // Test-only failpoint: state that appears after the guards
                // passed.
                let _ = std::process::Command::new("sh").arg("-c").arg(cmd).status();
            }
            if !self.recheck(&wt, primary, &mut approved, merged.is_some()) {
                return false;
            }
            if !approved.kept.is_empty() && !self.keep_files(&wt, primary, &approved.kept) {
                return false;
            }
            if unlock && !self.step(&format!("unlocking the worktree at {wt}"), "git", &["-C", path, "worktree", "unlock", &wt]) {
                eprintln!("merge-cleanup: refusing to remove {wt} — could not unlock it");
                return false;
            }
            let scratch_names = collapse_nested_worktrees(&wt, &approved.scratch);
            // Inner first: `remove --force` on the parent deletes a nested
            // worktree's files but leaves it registered. Each is removed
            // against its own repo, which may not be this one.
            for n in approved.nested.iter().rev() {
                let git_dir = format!("--git-dir={}", n.common_dir);
                // A locked worktree needs --force twice; only --discard says
                // the lock may go.
                let mut args = vec![git_dir.as_str(), "worktree", "remove", "--force"];
                if self.discard {
                    args.push("--force");
                }
                args.push(&n.path);
                if !self.step(&format!("removing the nested worktree at {}", n.path), "git", &args) {
                    eprintln!("merge-cleanup: refusing to remove {wt} — could not remove the nested worktree at {}", n.path);
                    return false;
                }
            }
            if !self.step(&format!("removing the linked worktree at {wt}"), "git", &["-C", path, "worktree", "remove", "--force", &wt]) {
                eprintln!("merge-cleanup: could not remove the worktree at {wt}; nothing more cleaned up");
                return false;
            }
            let verb = if self.dry { "would remove" } else { "removing" };
            for dir in &approved.empty_dirs {
                safe_println!("{verb} the empty ignored directory at {wt}/{}", dir);
            }
            if !approved.scratch.is_empty() {
                // Every file, uncapped: the loss is irreversible. Collapsed
                // before the removal, which took the `.git` entries the
                // collapse reads.
                let verb = if self.dry { "would discard" } else { "discarded" };
                safe_println!("{verb} {} scratch file(s) in {wt}:", approved.scratch.len());
                for f in &scratch_names {
                    safe_println!("  {f}");
                }
            }
        }
        self.chatter_step("pruning stale worktree entries", "git", &["-C", path, "worktree", "prune"]);

        // Step 4: the local branch.
        if head_of(primary).as_deref() == Some(b) {
            let switched = if quiet_ok("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/heads/{default}")]) {
                self.step(&format!("switching {primary} off {b} onto {default}"), "git", &["-C", primary, "checkout", "-q", &default])
            } else {
                self.step(
                    &format!("switching {primary} off {b} onto a fresh {default}"),
                    "git",
                    &["-C", primary, "checkout", "-q", "-b", &default, "--track", &format!("origin/{default}")],
                )
            };
            if !switched {
                return false;
            }
        }
        if quiet_ok("git", &["-C", path, "show-ref", "-q", "--verify", &format!("refs/heads/{b}")]) {
            if !self.delete_local(path, b) {
                return false;
            }
        } else {
            skip("the local branch delete", &format!("no local {b}"));
        }

        for a in &extra_branches {
            if !self.delete_local(path, a) {
                return false;
            }
        }

        // Step 5: the remote branch.
        match remote_branch(path, b) {
            RemoteBranch::Present => {
                if !self.step(&format!("deleting remote branch {b}"), "git", &["-C", path, "push", "origin", "--delete", b]) {
                    self.remote_delete_failed = true;
                    eprintln!("merge-cleanup: could not delete remote branch {b}; re-run: git -C {path} push origin --delete {b}");
                }
            }
            RemoteBranch::Absent => skip("the remote branch delete", &format!("origin has no {b}")),
            RemoteBranch::Unknown => {
                self.remote_delete_failed = true;
                eprintln!("merge-cleanup: could not look up remote branch {b} on origin; re-run: git -C {path} push origin --delete {b}");
            }
        }

        // Step 6: fast-forward the primary checkout.
        if head_of(primary).as_deref() == Some(default.as_str()) {
            self.fast_forward_and_rebuild(primary, &default);
        } else {
            skip("the fast-forward", &format!("{primary} is not on {default}"));
        }

        // Step 7, the ticket. Runs on a failed step 5 too: the PR merged
        // either way. A failed clear sets `claim_clear_failed` and never
        // returns false, which to both callers means the branch and worktree
        // are still there.
        let (pr, slice) = merged.as_ref().map_or((None, false), |m| (m.pr.as_deref(), m.slice));
        self.claim_clear_failed = !self.clear_landed_claims(path, b, pr, slice);
        // Step 8: the run file. The worker is gone, so its clump ends here.
        if !self.dry
            && let Some(c) = clump.filter(|c| !c.is_settled())
            && !self.settle(path, &c, merged.as_ref(), b)
        {
            self.claim_clear_failed = true;
        }
        true
    }
}

/// `Ok(())` when `extra` holds no commits missing from `origin/<default>` (or
/// `b`'s recorded `spec-*` base); `Err(why)` otherwise.
pub(super) fn check_extra_branch_on_base(path: &str, default: &str, b: &str, extra: &str) -> Result<(), String> {
    let mut bases = vec![format!("origin/{default}")];
    bases.extend(recorded_spec_base(path, b).map(|s| format!("origin/{s}")));
    bases.retain(|r| quiet_ok("git", &["-C", path, "show-ref", "-q", "--verify", &format!("refs/remotes/{r}")]));
    let mut args = vec!["-C", path, "rev-list", "--count", extra, "--not"];
    args.extend(bases.iter().map(String::as_str));
    match quiet_stdout("git", &args).and_then(|n| n.parse::<u64>().ok()) {
        Some(0) => Ok(()),
        held => Err(held.map_or_else(
            || "git could not count them".to_string(),
            |n| format!("it holds {n} commit(s) not on {}", bases.join(" or ")),
        )),
    }
}

fn branch_holds_nothing_not_on_base(path: &str, default: &str, b: &str, extra: &str) -> bool {
    match check_extra_branch_on_base(path, default, b, extra) {
        Ok(()) => true,
        Err(why) => {
            eprintln!("merge-cleanup: refusing to delete {extra} — {why}; nothing cleaned up");
            false
        }
    }
}

/// The table word for a cleanup whose remote delete or claim clear failed.
/// Shared by --sweep and --reap, so a half-done cleanup is worded the same in
/// both and never reads as if the branch survived.
pub(super) fn partly_done(verb: &str, remote_failed: bool, claim_failed: bool) -> String {
    match (remote_failed, claim_failed) {
        (true, true) => format!("{verb}, remote branch and claim not cleared"),
        (true, false) => format!("{verb}, remote branch not deleted"),
        (false, true) => format!("{verb}, claim not cleared"),
        (false, false) => unreachable!(),
    }
}

/// What `git ls-remote --exit-code --heads origin refs/heads/<b>` said.
pub(super) enum RemoteBranch {
    Present,
    Absent,
    /// Any other failure — auth, an unreachable origin, a git that did not
    /// run: the lookup never answered.
    Unknown,
}

/// A lookup past its bound, or one that could not start, says why on
/// stderr before the caller reports the branch as unknown.
pub(super) fn remote_branch(path: &str, b: &str) -> RemoteBranch {
    // The full ref: a bare name also matches any branch ending `/<b>`.
    let full = format!("refs/heads/{b}");
    let args = ["-C", path, "ls-remote", "--exit-code", "--heads", "origin", &full];
    match quiet_code_bounded("git", &args, env_ms_or("LANE_REMOTE_QUERY_TIMEOUT_MS", 60_000)) {
        Ok(Some(0)) => RemoteBranch::Present,
        Ok(Some(2)) => RemoteBranch::Absent,
        Ok(_) => RemoteBranch::Unknown,
        Err(e) => {
            eprintln!("merge-cleanup: {e}");
            RemoteBranch::Unknown
        }
    }
}
