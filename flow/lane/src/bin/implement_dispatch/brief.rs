//! The worker's brief and the notes around it.

use super::*;

/// Where a subagent worker writes its scratch files (#2920). Every subagent of
/// a session inherits that session's scratchpad, so without a folder per ticket
/// one worker reads a sibling's `seam.log` as its own. `lowest` is the
/// ticket the branch is named for.
pub(crate) fn scratch_note(lowest: &str) -> String {
    format!(
        " -- Scratch: sibling workers share your session's scratchpad, so keep every scratch file you would put there \
under `<scratchpad>/{lowest}/`, <scratchpad> being the directory your environment names."
    )
}

/// Review tier an `agy` subagent worker passes to `review_launch.py`, derived
/// from its own `--model` tier (`pro` for `flash`/`pro`, `inherit` for
/// `inherit`).
pub(crate) fn review_model_note(review_model: &str) -> String {
    format!(" -- Review wave: pass review_launch.py --review-model {review_model} (required on agy).")
}

/// Whether git ignores `path` in the checkout at `primary`. `check-ignore`
/// exits 0 (ignored) or 1 with no output (not ignored); anything else is git
/// failing, reported in git's own words.
pub(crate) fn path_is_ignored(primary: &str, path: &str) -> Result<bool, String> {
    let out = run_timeout("git", &["-C", primary, "check-ignore", "--", path], git_query_timeout())
        .map_err(|e| format!("git check-ignore {path} in {primary} could not run: {e}"))?;
    if out.success {
        Ok(true)
    } else if out.combined.trim().is_empty() {
        Ok(false)
    } else {
        Err(format!("git check-ignore {path} in {primary} failed: {}", out.combined.trim()))
    }
}

/// Keeps `.claude/worktrees/` out of `git status` in the primary checkout.
/// When git does not already ignore the workspace path, appends
/// `/.claude/worktrees/` to the repo's `info/exclude`: no commit in the target
/// repo, and it holds while another session edits `main`. A path already
/// ignored, by the repo's `.gitignore` or a global one, leaves the file alone.
/// A symlinked `.claude` is the untracked entry `git status` shows, and git
/// will not answer for paths beyond it, so that case checks and excludes
/// `/.claude` itself. Fails, rather than carrying on, when the path is still
/// not ignored after the write: a later `.gitignore` negation outranks
/// `info/exclude`, and a second dispatch finds the line already there.
pub(crate) fn ensure_workspaces_ignored(primary: &str, branch: &str) -> Result<(), String> {
    let symlinked = std::fs::symlink_metadata(Path::new(primary).join(".claude"))
        .map(|m| m.file_type().is_symlink())
        .unwrap_or(false);
    let (path, line) = if symlinked {
        (".claude".to_string(), "/.claude")
    } else {
        (format!(".claude/worktrees/{branch}"), "/.claude/worktrees/")
    };
    if path_is_ignored(primary, &path)? {
        return Ok(());
    }
    let rel = stdout_bounded("git", &["-C", primary, "rev-parse", "--git-path", "info/exclude"], git_query_timeout())?;
    let exclude = Path::new(primary).join(rel.trim());
    let old = match std::fs::read_to_string(&exclude) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(format!("could not read {}: {e}", exclude.display())),
    };
    if !old.lines().any(|l| l == line) {
        if let Some(dir) = exclude.parent() {
            std::fs::create_dir_all(dir).map_err(|e| format!("could not create {}: {e}", dir.display()))?;
        }
        let sep = if old.is_empty() || old.ends_with('\n') { "" } else { "\n" };
        std::fs::write(&exclude, format!("{old}{sep}{line}\n")).map_err(|e| format!("could not write {}: {e}", exclude.display()))?;
    }
    if path_is_ignored(primary, &path)? {
        Ok(())
    } else {
        Err(format!("{} lists {line} but git still does not ignore {path}", exclude.display()))
    }
}

/// The clump as a report names it: `#395 #396`.
pub(crate) fn numbered(ns: &[String]) -> String {
    ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")
}

/// The notes this run read, each empty or ` -- `-led, for the brief's tail.
pub(crate) struct Notes<'a> {
    pub(crate) summary: &'a str,
    pub(crate) waived: &'a str,
}

/// A plain dispatch's one-line brief, what `--subagent` prints. A subagent's
/// controller is the bare word `subagent`.
pub(crate) fn plain_brief(args: &Args, ns: &[String], tickets: &[Ticket], tier: &str, controller: &str, base: &Base, notes: &Notes) -> String {
    // The whole clump, lowest first: the worker builds every ticket in it and
    // its one PR closes them all.
    let marker = if tickets.iter().any(|t| t.chris_merges) { " --chris-merges" } else { "" };
    let run_flag = args.run.as_ref().map_or_else(String::new, |id| format!(" --run {id}"));
    let base_note = match base {
        Base::Slice { spec } => slice_note(spec),
        _ => String::new(),
    };
    // Only a clump carries the note: a lone ticket has no internal blockers,
    // no sibling shas and one report already.
    let note = if ns.len() > 1 { CLUMP_NOTE } else { "" };
    let Notes { summary, waived } = notes;
    format!("/implement {} --tier {tier} --controller {controller}{marker}{run_flag}{base_note}{summary}{note}{waived}", ns.join(" "))
}
