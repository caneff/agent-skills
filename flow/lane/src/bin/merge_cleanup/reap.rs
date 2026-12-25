
use super::*;

impl Cleanup {
    /// `--reap`: one repo's own `implement-*` workspaces, each torn down by
    /// `cleanup_branch`. Dry run by default, unlike the other two forms,
    /// because it acts on workspaces nobody named. It never discards and never
    /// forces: a workspace the single-branch guards would refuse is named and
    /// skipped.
    pub(super) fn reap(&mut self, repo: &str, yes: bool) -> ExitCode {
        // Every git call anchors at the primary checkout, never the path the
        // run was pointed at: a run started inside a workspace would `git -C`
        // into the directory it had just removed and call every later
        // workspace unmerged. A failed listing stops the run: it is not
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
        let act = yes && !self.dry;
        let header = if act { "reap plan" } else { "reap plan (dry run)" };
        safe_println!("{header}: {} implement-* workspace(s) under {scope}", candidates.len());
        let mut plan = Vec::new();
        for (wt, branch) in candidates {
            let held = self.reap_hold(&anchor, &wt, &branch);
            safe_println!("  {wt}  {}", held.as_deref().unwrap_or(if act { "to reap" } else { "would reap" }));
            plan.push((wt, branch, held));
        }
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
        rc
    }

    fn reap_one(&mut self, anchor: &str, wt: &str, b: &str) -> Reaped {
        // `cleanup_branch` resolves the branch for itself, and a branch moved
        // since the plan would put a worktree the plan never listed in reach,
        // so the scope is proved again here, at the destructive call. A branch
        // whose worktree went away still cleans up. The primary checkout
        // counts as a holder: `cleanup_branch` would switch it off the branch
        // and delete it. A failed listing is not "no holder": it refuses.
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
        if !self.cleanup_branch(anchor, b, &listing) {
            // Which guard refused is on stderr already; ask again what holds
            // the workspace, so a refusal is not reported as a failed run.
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

    /// Why the reaper leaves a workspace alone, if it does. Changes nothing on
    /// disk, but is not free: `is_merged` asks the tracker and fetches.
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
    PartlyGone(String),
    Refused(String),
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

/// The reaper's candidates: linked worktrees under the primary checkout's
/// `.claude/worktrees/` or `agy`'s `~/.gemini/antigravity-cli/worktrees/` that
/// hold an `implement-*` branch, as (worktree path, branch) in path order. A
/// worktree elsewhere on disk is left out however its branch is named.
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
