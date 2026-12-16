//! `--sweep` and its plan table, and `--reap` over one repo's implement
//! workspaces.

use super::*;

impl Cleanup {
    pub(super) fn sweep(&mut self, root: &str, yes: bool) -> ExitCode {
        let mut repos = Vec::new();
        let mut plan = Vec::new();
        let mut kept = Vec::new();
        // The plan: every merged branch, with its distance past its merge
        // proof, before anything is touched.
        for (d, listing) in repos_under(root) {
            match &listing {
                Ok(w) => repos.push((d.clone(), w.primary().to_string())),
                Err(e) => skip("the stale-worktree report", e),
            }
            let default = default_branch(Path::new(&d));
            let heads = quiet_stdout("git", &["-C", &d, "for-each-ref", "--format=%(refname:short)", "refs/heads/"]).unwrap_or_default();
            for b in heads.lines().filter(|b| !b.is_empty() && *b != default) {
                if let Some(m) = self.is_merged(&d, b) {
                    if let Some(why) = keep_reason(&d, b) {
                        kept.push(format!("  kept {} {b}: {why}", repo_name(&d)));
                        continue;
                    }
                    let n = quiet_stdout("git", &["-C", &d, "rev-list", "--count", &format!("{}..{b}", m.at)]).unwrap_or_else(|| "?".into());
                    let (files, held) = worktree_plan(listing.as_ref().ok(), b);
                    plan.push(PlanRow { repo: d.clone(), branch: b.to_string(), unlanded: unlanded_text(&n, &m.by), files, held });
                }
            }
        }
        for line in &kept {
            safe_println!("{line}");
        }
        if !plan.is_empty() {
            let header = if self.dry { "sweep plan (dry run)" } else { "sweep plan" };
            safe_println!("{header}: {} merged branch(es) under {root}", plan.len());
            for row in &plan {
                let files = match (&row.files, row.held) {
                    (None, _) => String::new(),
                    (Some(files), None) => format!("  worktree: {files}"),
                    (Some(files), Some(held)) => format!("  worktree: {files} ({held})"),
                };
                safe_println!("  {} {}  {}{files}", row.name(), row.branch, row.unlanded);
            }
            // Nothing is deleted until confirmed. A closed or non-terminal
            // stdin is not a yes: an unattended sweep needs --yes on the line,
            // and it is told so rather than asked a question nobody can
            // answer. The question goes to stderr, so a sweep piped into
            // `tee` or `less` still shows it.
            if !self.dry && !yes {
                if !std::io::stdin().is_terminal() {
                    return die("stdin is not a terminal; pass --yes");
                }
                eprint!("delete these branches and their worktrees? [y/N] ");
                let mut ans = String::new();
                let _ = std::io::stdin().read_line(&mut ans);
                // A deliberate no is an answer, not a failure: the operator
                // who reads the plan and declines still gets the stale
                // report, and a wrapper sees success.
                if !matches!(ans.trim(), "y" | "Y" | "yes" | "YES") {
                    eprintln!("merge-cleanup: nothing deleted (answer y, or pass --yes)");
                    self.report_stale(&repos);
                    return ExitCode::SUCCESS;
                }
            }
        }
        let mut rc = ExitCode::SUCCESS;
        let mut rows = Vec::new();
        for row in &plan {
            // A worktree with work in it is left for the single-branch form
            // with --discard; --yes answers the plan, not for those files.
            if let Some(held) = row.held {
                rows.push([row.name().to_string(), row.branch.clone(), held.to_string(), row.unlanded.clone()]);
                continue;
            }
            safe_println!("== {} {}", row.repo.trim_end_matches('/'), row.branch);
            // Listed again for each row: an earlier row's cleanup in the
            // same repo has removed a worktree since pass 1 read it.
            let cleaned = match worktree::list(&row.repo) {
                Ok(listing) => self.cleanup_branch(&row.repo, &row.branch, &listing),
                Err(e) => {
                    eprintln!("merge-cleanup: {e}");
                    false
                }
            };
            let verdict = if !cleaned {
                rc = ExitCode::FAILURE;
                "FAILED".to_string()
            } else if self.claim_clear_failed || self.remote_delete_failed {
                rc = ExitCode::FAILURE;
                partly_done("cleaned", self.remote_delete_failed, self.claim_clear_failed)
            } else {
                "cleaned".to_string()
            };
            rows.push([row.name().to_string(), row.branch.clone(), verdict, row.unlanded.clone()]);
        }
        safe_println!();
        safe_println!("sweep summary");
        if rows.is_empty() {
            safe_println!("  nothing merged to clean up under {root}");
        } else {
            print_table(&rows);
        }
        self.report_stale(&repos);
        self.close_removed_herdr_workspaces();
        rc
    }
}

struct PlanRow {
    repo: String,
    branch: String,
    unlanded: String,
    /// The file counts of the linked worktree holding the branch, if any.
    files: Option<String>,
    /// Why the sweep leaves this branch and its worktree alone, if it does.
    held: Option<&'static str>,
}

/// A sweep plan row's worktree counts and hold: the modified, untracked and
/// ignored counts of the linked worktree holding `b`, and a hold when it has
/// work a removal would lose — or when git cannot say whether it does. Row
/// only, never a removal target: a `listing` git could not produce (`None`)
/// prints an unheld row rather than an accurate "could not tell" one —
/// misleading, not destructive, since nothing downstream of this row
/// removes anything.
fn worktree_plan(listing: Option<&Worktrees>, b: &str) -> (Option<String>, Option<&'static str>) {
    let Some((wt, primary)) = listing.and_then(|w| Some((w.linked_holding(b)?, w.primary()))) else { return (None, None) };
    match WorktreeFiles::read(wt, primary) {
        None => (Some("git status failed".into()), Some("unreadable, not removed")),
        // Only merged branches are planned, so scratch is not work here.
        Some(mut f) => {
            f.drop_scratch();
            (Some(f.counts()), f.is_dirty().then_some("dirty, not removed"))
        }
    }
}

impl PlanRow {
    fn name(&self) -> &str {
        repo_name(&self.repo)
    }
}

fn repo_name(dir: &str) -> &str {
    dir.trim_end_matches('/').rsplit('/').next().unwrap_or("")
}

/// The repos one level under `root`, each once, with its worktree listing.
/// A linked worktree under the root is the same repo as its primary
/// checkout: the primary's directory stands for it when that is under the
/// root too, else the first of its worktrees. A directory git cannot list
/// stays, since nothing says which repo it is.
fn repos_under(root: &str) -> Vec<(String, Result<Worktrees, String>)> {
    let mut found: Vec<_> = subdirs(root.trim_end_matches('/'))
        .into_iter()
        .map(|d| format!("{root}/{}/", repo_name(&d)))
        .filter(|d| quiet_ok("git", &["-C", d, "rev-parse", "--git-dir"]))
        .map(|d| {
            let listing = worktree::list(&d);
            (d, listing)
        })
        .collect();
    // Stable, so only primary checkouts move ahead.
    found.sort_by_key(|(d, l)| !l.as_ref().is_ok_and(|w| resolved_under(d) == resolved_under(w.primary())));
    let mut seen = std::collections::HashSet::new();
    found.retain(|(_, l)| l.as_ref().map_or(true, |w| seen.insert(w.primary().to_string())));
    found.sort_by(|a, b| a.0.cmp(&b.0));
    found
}

/// The branch shapes agents cut: `implement-dispatch`'s tickets and specs,
/// prototypes, Claude Code's and herdr's worktrees, and sandcastle's.
const AGENT_PREFIXES: [&str; 6] = ["implement-", "spec-", "prototype/", "worktree-", "worktree/", "sandcastle/"];

/// Why the sweep leaves a merged branch alone, if it does. Being level with
/// the default branch is no proof a published branch is finished: a repo
/// that lands on `dev` promotes to a `main` that sits exactly there. So a
/// long-lived name is never planned, and any other name no agent cuts is
/// planned only when origin answers that it has no such branch.
fn keep_reason(path: &str, b: &str) -> Option<&'static str> {
    if matches!(b, "main" | "master" | "dev" | "develop") || b.starts_with("release") || b.starts_with("prod") {
        return Some("a long-lived branch name");
    }
    if AGENT_PREFIXES.iter().any(|p| b.starts_with(p)) {
        return None;
    }
    match remote_branch(path, b) {
        RemoteBranch::Absent => None,
        RemoteBranch::Present => Some("not an agent's branch name, and origin has it"),
        RemoteBranch::Unknown => Some("not an agent's branch name, and origin could not be asked for it"),
    }
}

/// How far a branch is past the sha its merge proof covers — printed beside
/// every sweep deletion. Zero is the healthy case (a squash merge lands the
/// whole branch, so counting against main would show a number on every
/// row); anything else is a branch the proof does not cover, and must be
/// read. `n` is `?` when git cannot say.
fn unlanded_text(n: &str, by: &str) -> String {
    let plural = if n == "1" { "" } else { "s" };
    format!("{n} commit{plural} past {by}")
}

/// Each column padded to its widest cell, two spaces between columns, the
/// last column unpadded.
fn print_table(rows: &[[String; 4]]) {
    let mut widths = [0usize; 4];
    for row in rows {
        for (i, cell) in row.iter().enumerate() {
            let w = cell.chars().count() + if i == 0 { 2 } else { 0 };
            widths[i] = widths[i].max(w);
        }
    }
    for row in rows {
        let mut line = String::new();
        for (i, cell) in row.iter().enumerate() {
            let cell = if i == 0 { format!("  {cell}") } else { cell.clone() };
            if i == row.len() - 1 {
                line.push_str(&cell);
            } else {
                line.push_str(&format!("{cell:<width$}  ", width = widths[i]));
            }
        }
        safe_println!("{line}");
    }
}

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
        let root = worktrees_root(&anchor);
        let candidates = implement_workspaces(&listing);
        if candidates.is_empty() {
            safe_println!("nothing to reap under {root}");
            return ExitCode::SUCCESS;
        }
        // --dry-run wins over --yes: the safer of two answers about whether
        // to remove is the one a run that was given both should take.
        let act = yes && !self.dry;
        let header = if act { "reap plan" } else { "reap plan (dry run)" };
        safe_println!("{header}: {} implement-* workspace(s) under {root}", candidates.len());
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
        (!live.is_empty()).then(|| format!("live session, not removed: {}", live.join(", ")))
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

/// The reaper's candidates: the linked worktrees in `listing` that sit under
/// the primary checkout's own `.claude/worktrees/` and hold a branch named
/// `implement-*`, as (worktree path, branch), in path order. Nothing outside
/// the repo can appear — `git worktree list` only ever reports the repo's
/// own — and a worktree elsewhere on disk is left out however its branch is
/// named.
fn implement_workspaces(listing: &Worktrees) -> Vec<(String, String)> {
    let Some(root) = resolved_under(&worktrees_root(listing.primary())) else { return Vec::new() };
    let mut found: Vec<(String, String)> = listing
        .linked()
        .iter()
        .filter_map(|w| Some((w.path.as_str(), w.branch.as_deref()?)))
        .filter(|(path, b)| {
            b.starts_with("implement-")
                // Both sides resolved, the same way the cwd hold resolves
                // them: a path that cannot be proved inside the root is not
                // a candidate. git records a worktree by its resolved path,
                // so this is the class closed rather than a hole plugged
                && resolved_under(path).is_some_and(|here| in_tree(&here, &root))
        })
        .map(|(path, b)| (path.to_string(), b.to_string()))
        .collect();
    found.sort();
    found
}
