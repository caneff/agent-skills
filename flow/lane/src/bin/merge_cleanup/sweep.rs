//! `--sweep` and its plan table.

use super::*;

impl Cleanup {
    pub(super) fn sweep(&mut self, root: &str, yes: bool) -> ExitCode {
        let root_dir = root.trim_end_matches('/');
        let mut repos = Vec::new();
        let mut plan = Vec::new();
        // The plan: every merged branch, with its distance past its merge
        // proof, before anything is touched.
        for d in subdirs(root_dir) {
            let d = format!("{root}/{}/", d.rsplit('/').next().unwrap_or(""));
            if !quiet_ok("git", &["-C", &d, "rev-parse", "--git-dir"]) {
                continue;
            }
            let listing = worktree::list(&d);
            match &listing {
                Ok(w) => repos.push((d.clone(), w.primary().to_string())),
                Err(e) => skip("the stale-worktree report", e),
            }
            let default = default_branch(Path::new(&d));
            let heads = quiet_stdout("git", &["-C", &d, "for-each-ref", "--format=%(refname:short)", "refs/heads/"]).unwrap_or_default();
            for b in heads.lines().filter(|b| !b.is_empty() && *b != default) {
                if let Some(m) = self.is_merged(&d, b) {
                    let n = quiet_stdout("git", &["-C", &d, "rev-list", "--count", &format!("{}..{b}", m.at)]).unwrap_or_else(|| "?".into());
                    let (files, held) = worktree_plan(listing.as_ref().ok(), b);
                    plan.push(PlanRow { repo: d.clone(), branch: b.to_string(), unlanded: unlanded_text(&n, &m.by), files, held });
                }
            }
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
        self.repo.trim_end_matches('/').rsplit('/').next().unwrap_or("")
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
