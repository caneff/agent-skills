//! `--reap` over one repo's implement workspaces.

use super::*;

impl Cleanup {
    /// `--reap`: one repo's own `implement-*` workspaces, each torn down by
    /// `cleanup_branch`, unchanged. Dry run by default — the
    /// opposite of the other two forms — because it acts on workspaces
    /// nobody named. It never discards and never forces: a workspace the
    /// single-branch guards would refuse is named and skipped, which is the
    /// safety property, not an obstacle.
    pub(super) fn reap(&mut self, repo: &str, yes: bool) -> ExitCode {
        // Every git call anchors at the primary checkout, never at the path
        // the run was pointed at: with no --repo that path is the cwd, and a
        // run started inside a workspace would `git -C` its way into the
        // directory it had just removed — reaping one workspace and then
        // calling every workspace after it unmerged. A repo whose primary
        // checkout git cannot name stops the run: a failed listing is not
        // "nothing to reap".
        let listing = match worktree::list(repo) {
            Ok(w) => w,
            Err(e) => return die(e),
        };
        let anchor = listing.primary().to_string();
        let scope = format!("{} or {}", worktrees_root(&anchor), agy_worktrees_root(&self.home));
        let candidates = implement_workspaces(&listing, &self.home);
        if candidates.is_empty() {
            safe_println!("nothing to reap under {scope}");
            return ExitCode::SUCCESS;
        }
        // --dry-run wins over --yes: the safer of two answers about whether
        // to remove is the one a run that was given both should take.
        let act = yes && !self.dry;
        let header = if act { "reap plan" } else { "reap plan (dry run)" };
        safe_println!("{header}: {} implement-* workspace(s) under {scope}", candidates.len());
        // The plan: every workspace and its disposition, before any of them
        // is touched, so a removal never runs ahead of its own report.
        let mut plan = Vec::new();
        for (wt, branch) in candidates {
            let held = self.reap_hold(&anchor, &wt, &branch);
            safe_println!("  {wt}  {}", held.as_deref().unwrap_or(if act { "to reap" } else { "would reap" }));
            plan.push((wt, branch, held));
        }
        // Pass 2 — the cleanup, through the single-branch path unchanged: it
        // re-runs every guard the plan only read, so a workspace that went
        // live or dirty since pass 1 still refuses.
        let mut rc = ExitCode::SUCCESS;
        let (mut reaped, mut ready, mut skipped, mut failed) = (0, 0, 0, 0);
        let mut verdicts = Vec::new();
        for (wt, branch, held) in plan {
            let verdict: String = match held {
                Some(held) => {
                    skipped += 1;
                    held
                }
                None if !act => {
                    ready += 1;
                    continue;
                }
                None => {
                    safe_println!("== {anchor} {branch}");
                    match self.reap_one(&anchor, &wt, &branch) {
                        Reaped::Gone(word) => {
                            reaped += 1;
                            word
                        }
                        Reaped::PartlyGone(word) => {
                            reaped += 1;
                            rc = ExitCode::FAILURE;
                            word
                        }
                        // A guard that refused between the plan and the
                        // removal is an answer, not a failure — the same
                        // reading --sweep gives a "dirty, not removed" row.
                        Reaped::Refused(held) => {
                            skipped += 1;
                            format!("{held} (refused at removal)")
                        }
                        Reaped::Failed => {
                            failed += 1;
                            rc = ExitCode::FAILURE;
                            "FAILED".into()
                        }
                    }
                }
            };
            // A dry run's plan above already said this about every
            // workspace; only the run that acted has anything to repeat.
            if act {
                verdicts.push((wt, verdict));
            }
        }
        let counts = if act {
            format!("{reaped} reaped, {skipped} skipped")
        } else {
            format!("{ready} would be reaped, {skipped} skipped (dry run; --yes removes)")
        };
        let counts = if failed > 0 { format!("{counts}, {failed} failed") } else { counts };
        safe_println!();
        safe_println!("reap summary: {counts}");
        for (wt, verdict) in verdicts {
            safe_println!("  {wt}  {verdict}");
        }
        self.close_removed_herdr_workspaces();
        rc
    }

    fn reap_one(&mut self, anchor: &str, wt: &str, b: &str) -> Reaped {
        // The plan named this workspace, but `cleanup_branch` resolves the
        // branch for itself. A branch moved between the two would put a
        // worktree the plan never listed — one outside .claude/worktrees/
        // included — in reach of the removal, so the scope is proved again
        // here, at the destructive call, and not only at enumeration. A
        // branch whose worktree simply went away still cleans up: there is
        // nothing left to remove out of scope. The primary checkout counts
        // as a holder: it is not a removal target, but a branch moved into
        // it is still not the branch the plan named, and `cleanup_branch`
        // would switch it off and delete it. A listing `git worktree list`
        // could not produce is not "no holder" either: read that way, it
        // reaped a branch this re-check could no longer actually vouch for,
        // so it refuses instead.
        let listing = match worktree::list(anchor) {
            Ok(w) => w,
            Err(e) => return Reaped::Refused(format!("could not list worktrees, not removed: {e}")),
        };
        if let Some(now) = listing.holding(b)
            && now != wt
        {
            return Reaped::Refused(format!("moved since the plan, not removed: {now} now holds {b}"));
        }
        if !in_reap_scope(wt, anchor, &self.home) {
            return Reaped::Refused(format!("{wt} is outside reap scope, not removed"));
        }
        // The same listing the scope was just proved on is the one the
        // cleanup acts on, so nothing can move between the two reads.
        if !self.cleanup_branch(anchor, b, &listing) {
            // Which guard refused is on stderr already; ask again what holds
            // the workspace, so a refusal reads as one rather than as a
            // failure of the run.
            return match self.reap_hold(anchor, wt, b) {
                Some(held) => Reaped::Refused(held),
                None => Reaped::Failed,
            };
        }
        if self.claim_clear_failed || self.remote_delete_failed {
            return Reaped::PartlyGone(partly_done("reaped", self.remote_delete_failed, self.claim_clear_failed));
        }
        Reaped::Gone("reaped".into())
    }

    /// Why the reaper leaves a workspace alone, if it does: the three
    /// refusals the single-branch path makes, plus this run's own cwd, read
    /// before anything is removed so the disposition line says what a
    /// removal would do. It changes nothing on disk — `is_merged` does ask
    /// the tracker and fetch, so it is not free, only harmless.
    fn reap_hold(&self, anchor: &str, wt: &str, b: &str) -> Option<String> {
        if in_tree(&cwd_path(), &resolved(wt)) {
            return Some("this run's own directory, not removed".into());
        }
        let landed = self.is_merged(anchor, b).is_some();
        if !landed && self.moot_without_commits(anchor, b).is_none() {
            return Some("not merged, not removed".into());
        }
        match WorktreeFiles::read(wt, anchor) {
            None => return Some("unreadable, not removed: git status failed".into()),
            Some(mut files) => {
                // Only a landed branch's scratch goes unasked, as in a single
                // removal: a no-commit branch is not landed.
                if landed {
                    files.drop_scratch();
                }
                if files.is_dirty() {
                    return Some(format!("dirty, not removed: {}", files.dirty_text()));
                }
            }
        }
        let live = self.occupancy(wt).live_items();
        if !live.is_empty() {
            return Some(format!("live session, not removed: {}", live.join(", ")));
        }
        if let Ok(Some(clump)) = runs::clump_holding(&self.home, wt)
            && let Some(sb) = clump.subagent_branch()
        {
            let default = default_branch(Path::new(anchor));
            if sb != b
                && sb != default
                && quiet_ok("git", &["-C", anchor, "show-ref", "-q", "--verify", &format!("refs/heads/{sb}")])
                && let Err(why) = branch::check_extra_branch_on_base(anchor, &default, b, sb)
            {
                return Some(format!("{sb} not removed: {why}"));
            }
        }
        None
    }
}

enum Reaped {
    Gone(String),
    /// Gone, but a step after the removal did not run — `partly_done` words it.
    PartlyGone(String),
    /// A guard refused, and names itself.
    Refused(String),
    /// The cleanup failed with no guard holding the workspace.
    Failed,
}

fn worktrees_root(primary: &str) -> String {
    format!("{primary}/.claude/worktrees")
}

fn in_reap_scope(path: &str, primary: &str, home: &str) -> bool {
    let claude_root = resolved_under(&worktrees_root(primary));
    let agy_root = resolved_under(&agy_worktrees_root(home));
    resolved_under(path).is_some_and(|here| {
        [claude_root.as_deref(), agy_root.as_deref()].into_iter().flatten().any(|root| in_tree(&here, root))
    })
}

/// The reaper's candidates: the linked worktrees in `listing` that sit under
/// the primary checkout's own `.claude/worktrees/` or `agy`'s
/// `~/.gemini/antigravity-cli/worktrees/` (registered for this repo) and hold a
/// branch named `implement-*`, as (worktree path, branch), in path order.
/// Nothing outside the repo can appear — `git worktree list` only ever reports
/// the repo's own — and a worktree elsewhere on disk is left out however its
/// branch is named.
fn implement_workspaces(listing: &Worktrees, home: &str) -> Vec<(String, String)> {
    let mut found: Vec<(String, String)> = listing
        .linked()
        .iter()
        .filter_map(|w| Some((w.path.as_str(), w.branch.as_deref()?)))
        .filter(|(path, b)| b.starts_with("implement-") && in_reap_scope(path, listing.primary(), home))
        .map(|(path, b)| (path.to_string(), b.to_string()))
        .collect();
    found.sort();
    found
}
