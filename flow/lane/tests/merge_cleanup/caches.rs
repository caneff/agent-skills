//! Tests: caches, and ignored files under `.scratch/` beside them.

use super::*;

#[test]
fn a_worktree_holding_only_caches_is_removed_and_they_are_listed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r27", "implement-27");
    // A cache nested under a directory holding nothing else still counts.
    ignored_dirs(&r, &wt, &["node_modules", "sub/__pycache__", "target", ".venv", ".pytest_cache", ".ruff_cache", ".mypy_cache"]);
    let names = ".mypy_cache/, .pytest_cache/, .ruff_cache/, .venv/, node_modules/ and 2 more";
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    let want = format!("would discard 7 cache file(s) in {}: {names}", wt.display());
    assert!(run.ok && run.has(&want) && wt.join("target/x").is_file(), "{}", run.text());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("discarding 7 cache file(s) in {}: {names}", wt.display())), "{}", run.text());
}

#[test]
fn a_worktree_holding_only_pants_workdir_logs_is_removed_without_discard() {
    // Pants's workdir `.pants.d/` held the only ignored files in two drains,
    // and each worktree came out only on `--discard`.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r33", "implement-33");
    std::fs::write(r.join(".git/info/exclude"), ".pants.d/\n").unwrap();
    std::fs::create_dir_all(wt.join(".pants.d/workdir/run-tracker/pants_run_1/logs")).unwrap();
    for f in [".pants.d/workdir/exceptions.log", ".pants.d/workdir/pants.log", ".pants.d/workdir/run-tracker/pants_run_1/logs/x"] {
        std::fs::write(wt.join(f), "log\n").unwrap();
    }
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("discarding 1 cache file(s) in {}: .pants.d/", wt.display())), "{}", run.text());
}

#[test]
fn caches_git_lists_by_their_contents_or_as_a_symlink_are_still_caches() {
    // pytest writes `*` into its own .gitignore, so git lists what is inside
    // `.pytest_cache/`; a symlinked `node_modules` is listed with no
    // trailing slash.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r28", "implement-28");
    std::fs::write(r.join(".git/info/exclude"), "node_modules\n").unwrap();
    std::fs::create_dir_all(wt.join(".pytest_cache/v")).unwrap();
    std::fs::write(wt.join(".pytest_cache/.gitignore"), "*\n").unwrap();
    std::fs::write(wt.join(".pytest_cache/v/x"), "x\n").unwrap();
    std::os::unix::fs::symlink(c.root(), wt.join("node_modules")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("discarding 3 cache file(s) in {}:", wt.display())), "{}", run.text());
}

#[test]
fn an_ignored_file_under_a_folder_merely_named_like_a_cache_is_refused() {
    // Deny by default: `target/` here is neither ignored itself nor marked
    // fully ignored by its own .gitignore, so `run.log` is work.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r30", "implement-30");
    std::fs::write(r.join(".git/info/exclude"), "*.log\n").unwrap();
    std::fs::create_dir_all(wt.join("notes/target")).unwrap();
    std::fs::write(wt.join("notes/target/run.log"), "evidence\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: notes/target/run.log (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join("notes/target/run.log").is_file(), "{}", run.text());
}

#[test]
fn scratch_alongside_many_caches_is_listed_by_name_apart_from_the_cache_count() {
    // Scratch and caches are two distinctly labelled lines, every scratch file named, so `.scratch/` never hides in the cache list's
    // "and N more" tail.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r31", "implement-31");
    ignored_dirs(&r, &wt, &[".scratch", "node_modules", "target", ".venv", ".pytest_cache", ".ruff_cache", ".mypy_cache"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let scratch_idx = run.stdout.lines().position(|l| l.contains("discarded 1 scratch file(s)"));
    let name_idx = run.stdout.lines().position(|l| l == "  .scratch/x");
    assert!(scratch_idx.is_some() && name_idx > scratch_idx, "{}", run.text());
    assert!(run.stdout.lines().any(|l| l.contains("discarding 6 cache file(s)")), "{}", run.text());
}

#[test]
fn scratch_is_never_elided_behind_bulk_modified_and_untracked_names() {
    // dirty_text's name list must put ignored first in the chain: chained
    // after modified and untracked, 5+ of those names fill first_names'
    // NAMES_SHOWN and .scratch/ (the scarcest, least-recoverable class) falls
    // into "and N more" with nothing else naming it. Only an unlanded branch
    // refuses over scratch now, hence `--force`.
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r32", "implement-32");
    ignored_dirs(&r, &wt, &[".scratch"]);
    dirty(&wt, "modified");
    for name in ["a", "b", "c", "d"] {
        std::fs::write(wt.join(name), "unsaved\n").unwrap();
    }
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains("1 ignored file(s) would be lost: .scratch/x,"), "{}", run.text());
}

#[test]
fn six_or_more_ignored_names_are_summarised_by_directory() {
    // A refusal once printed 3,206 ignored paths (#2624): past NAMES_SHOWN
    // they are a count, the top directories and a few examples.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r33", "implement-33");
    ignored_dirs(&r, &wt, &["z1", "z2", "z3", "z4", "z5", "z6"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!(
        "merge-cleanup: refusing to remove {} — 6 ignored file(s) would be lost: [in z1/ 1, z2/ 1, z3/ 1, z4/ 1, z5/ 1 and 1 more directory; e.g. z1/x, z2/x, z3/x] (--discard overrides)",
        wt.display()
    );
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    // The --discard line is the only record of what was destroyed: every name.
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    let want = format!("--discard: {} — 6 ignored file(s) would be lost: z1/x, z2/x, z3/x, z4/x, z5/x, z6/x", wt.display());
    assert!(run.ok && run.has(&want), "{}", run.text());
}
