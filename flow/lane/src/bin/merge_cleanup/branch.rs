//! Deleting a branch, local and remote, and the single-branch cleanup.

use super::*;
use runs::{RunClump, clump_holding};

impl Cleanup {
    /// Step 4's delete. `-d` first: it is the honest question, and it
    /// succeeds on a real merge. A squash merge leaves the branch unmerged in
    /// git's eyes, so fall back to `-D` — step 2 has already proved the merge.
    fn delete_local(&self, path: &str, b: &str) -> bool {
        if self.dry {
            safe_println!("would delete local branch {b}");
            return true;
        }
        // The tip goes under refs/deleted first, so a wrong verdict is undone
        // with `git branch` rather than reflog forensics. A ref, not a note,
        // so the objects stay reachable past reflog expiry and gc. Keyed by
        // the tip's short sha: refs/deleted/foo would block a later
        // refs/deleted/foo/bar, and a second delete of the same name would
        // overwrite the tip the first record kept.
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

    /// Steps 3-6 for one branch. `listing` is the caller's one read of `git
    /// worktree list` for this cleanup (a listing git could not produce has
    /// already stopped the caller, so nothing here guesses which checkout
    /// holds what).
    pub(super) fn cleanup_branch(&mut self, path: &str, b: &str, listing: &Worktrees) -> bool {
        // Reset here, not by each caller: every path through this function
        // that reaches step 5 or 7 can set either flag, and a caller doing
        // several branches (the sweep) must not read a previous branch's
        // failure onto this one.
        self.claim_clear_failed = false;
        self.remote_delete_failed = false;
        let primary = listing.primary();
        let default = default_branch(Path::new(path));
        if b == default {
            eprintln!("merge-cleanup: refusing to delete the default branch {b}");
            return false;
        }
        // Kept, not discarded: step 7 needs the PR this landing came from,
        // and by then the branch is deleted, so the tip it was matched on is
        // gone and the match cannot be redone.
        let merged = if self.force {
            safe_println!("--force: skipping the merged check for {b}");
            None
        } else {
            match self.is_merged(path, b) {
                None => match self.moot_without_commits(path, b) {
                    // Nothing on the branch to lose; the file guards below
                    // still run.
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

        // A subagent's own branch (`worktree-agent-<id>`, which Claude Code
        // made for it, or the run file's `subagent-*` branch for `agy`) goes
        // with its worktree, but only when it holds nothing the base lacks.
        // Judged before anything is touched.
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

        // Step 3 — the workspace. A linked worktree holding the branch makes
        // `git branch -d` fail with "used by worktree", so it goes first, by
        // the path git itself reports — but never while a session is alive.
        if let Some(wt) = listing.linked_holding(b).map(str::to_string) {
            // Canonicalized here, before removal, while the directory still
            // exists to resolve — `remove_workspace` compares this against
            // `implement-dispatch`'s own canonicalized spelling, and after
            // `git worktree remove` below there is nothing left on disk to
            // canonicalize against.
            let wt_canonical = lane::workers::canonical_workspace_path(&wt);
            // A run file that cannot be read may hold a live subagent here:
            // refused before anything is touched (#2583).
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
            // Before the live-session guard, which closes idle panes: a
            // removal refused for its files must not have touched herdr.
            let Some(mut approved) = self.guard_files(&wt, primary, merged.is_some()) else {
                return false;
            };
            let Some(unlock) = self.guard_lock(&wt, listing) else {
                return false;
            };
            let Some(closed) = self.guard_live(&wt) else {
                return false;
            };
            self.removal_targets.push(wt.clone());
            #[cfg(debug_assertions)]
            if let Some(cmd) = env::var_os("MERGE_CLEANUP_AFTER_GUARDS") {
                // Test-only failpoint, absent from a release build: state
                // that appears after the guards passed.
                let _ = std::process::Command::new("sh").arg("-c").arg(cmd).status();
            }
            if !self.recheck(&wt, primary, &mut approved, &closed, merged.is_some()) {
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
            if self.step(&format!("removing the linked worktree at {wt}"), "git", &["-C", path, "worktree", "remove", "--force", &wt]) {
                // After the removal, never before it: these went with the
                // worktree, so the line accounts for what was actually taken.
                let verb = if self.dry { "would remove" } else { "removing" };
                for dir in &approved.empty_dirs {
                    safe_println!("{verb} the empty ignored directory at {wt}/{}", dir);
                }
                if !approved.scratch.is_empty() {
                    // Every file, one per line, none capped: the loss is
                    // irreversible. Collapsed before the removal, which took
                    // the `.git` entries the collapse reads.
                    let verb = if self.dry { "would discard" } else { "discarded" };
                    safe_println!("{verb} {} scratch file(s) in {wt}:", approved.scratch.len());
                    for f in &scratch_names {
                        safe_println!("  {f}");
                    }
                }
                // A dispatch's controller/worker record is bookkeeping
                // alongside the workspace, not something worth its own
                // guard — a dry run announces the removal without doing it,
                // so it must not also announce clearing a record that is
                // still there.
                if !self.dry && lane::workers::remove_workspace(Path::new(&self.home), &wt_canonical) {
                    safe_println!("cleared the controller's worker record for {wt}");
                }
                self.removed_worktrees.push(wt);
            }
        }
        self.chatter_step("pruning stale worktree entries", "git", &["-C", path, "worktree", "prune"]);

        // Step 4 — the local branch. Git refuses to delete a branch a
        // checkout holds, so move the primary off it first.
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

        // Step 5 — the remote branch, if the merge did not already drop it.
        // A denied or failed delete (branch protection, a race) must fail the
        // run and say the remote branch is still there.
        match remote_branch(path, b) {
            RemoteBranch::Present => {
                if !self.step(&format!("deleting remote branch {b}"), "git", &["-C", path, "push", "origin", "--delete", b]) {
                    self.remote_delete_failed = true;
                    eprintln!("merge-cleanup: could not delete remote branch {b}; re-run: git -C {path} push origin --delete {b}");
                }
            }
            RemoteBranch::Absent => skip("the remote branch delete", &format!("origin has no {b}")),
            // A lookup that never answered is not "origin has no branch" —
            // read as one, the run exited 0 with the branch still on
            // origin. Same partial failure as a denied delete.
            RemoteBranch::Unknown => {
                self.remote_delete_failed = true;
                eprintln!("merge-cleanup: could not look up remote branch {b} on origin; re-run: git -C {path} push origin --delete {b}");
            }
        }

        // Step 6 — fast-forward the primary checkout, so the next branch
        // starts from the merge rather than from behind it.
        if head_of(primary).as_deref() == Some(default.as_str()) {
            self.fast_forward_and_rebuild(primary, &default);
        } else {
            skip("the fast-forward", &format!("{primary} is not on {default}"));
        }

        // Step 7 — the ticket. `merge-cleanup` was the only place in the
        // lane that never cleared a landed claim, so a closed ticket kept
        // showing in-progress and assigned. An open issue (part of a bigger
        // ticket, or reopened) is left alone. Still runs on a failed step 5:
        // the PR merged either way, so the claim clears regardless of
        // whether the remote branch did. A failed clear does not make this
        // call return false — the git cleanup above it already succeeded
        // (or, per step 5, mostly did), and `false` here means "the branch
        // and worktree are still there" to both callers (the sweep table's
        // "cleaned" word, and `main`'s gate on `report_stale`). It sets
        // `claim_clear_failed` instead, for the caller to fold into its own
        // exit code, same as `remote_delete_failed`.
        let (pr, slice) = merged.as_ref().map_or((None, false), |m| (m.pr.as_deref(), m.slice));
        self.claim_clear_failed = !self.clear_landed_claims(path, b, pr, slice);
        // Step 8 — the run file. The worker is gone, so its clump ends there.
        // A clump left unsettled is the run file's claim not cleared, and
        // `settle` names the clump and the command that records it.
        if !self.dry
            && let Some(c) = clump.filter(|c| !c.is_settled())
            && !self.settle(path, &c, merged.as_ref(), b, &default)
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

/// The word for a branch whose git cleanup succeeded — the branch and
/// worktree are gone — but whose remote delete or claim clear did not
/// `verb` being the caller's own past tense for the cleanup. Shared by
/// --sweep and --reap so a half-done cleanup can never be called one thing
/// in one form's table and another in the other's, and so neither ever
/// reads like the branch survived; the exit code fails the run either way.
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
    /// Exit 2: the lookup answered, and origin has no such ref.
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
