//! Tests: dry-run blockers, worktree listing failures, `--quiet` and stale siblings.

use super::*;

#[test]
fn a_dry_run_names_an_ignored_non_cache_file_as_a_blocker_and_changes_nothing() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r40", "implement-1032a");
    std::fs::write(r.join(".git/info/exclude"), "build/\n.scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join("build")).unwrap();
    std::fs::write(wt.join("build/fast.so"), "artifact\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
    let origin = c.root().join("r40.origin.git");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert_eq!(
        blocker_lines(&run),
        vec!["blocker: ignored 1 file(s): build/fast.so".to_string(), "blocker: scratch 1 file(s): .scratch/evidence.log".to_string()],
        "{}",
        run.text()
    );
    assert!(wt.join("build/fast.so").is_file() && wt.join(".scratch/evidence.log").is_file(), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/open-one") && c.has_branch(&origin, "caneff/open-one"), "{}", run.text());
}

#[test]
fn a_dry_run_on_a_landed_branch_does_not_call_its_scratch_a_blocker() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r40b", "implement-1699a");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/evidence.log"), "x\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && blocker_lines(&run) == vec!["blockers: none".to_string()], "{}", run.text());
    assert!(run.has(&format!("would discard 1 scratch file(s) in {}:", wt.display())), "{}", run.text());
}

#[test]
fn a_dry_run_caps_the_scratch_blocker_at_the_first_names() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r42", "implement-1210a");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    for i in 1..=8 {
        std::fs::write(wt.join(format!(".scratch/f{i}.log")), "kept\n").unwrap();
    }
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert_eq!(
        blocker_lines(&run),
        vec!["blocker: scratch 8 file(s): .scratch/f1.log, .scratch/f2.log, .scratch/f3.log, .scratch/f4.log, .scratch/f5.log and 3 more".to_string()],
        "{}",
        run.text()
    );
}

#[test]
fn a_dry_run_names_a_nested_git_worktree_in_scratch_as_one_entry() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r43", "implement-1210b");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/verify-mut");
    std::fs::create_dir_all(nested.join("src/deep")).unwrap();
    std::fs::write(nested.join(".git"), "gitdir: /elsewhere\n").unwrap();
    for i in 1..=8 {
        std::fs::write(nested.join(format!("src/deep/f{i}.rs")), "x\n").unwrap();
    }
    std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert_eq!(
        blocker_lines(&run),
        vec!["blocker: scratch 10 file(s): .scratch/evidence.log, .scratch/verify-mut/".to_string()],
        "{}",
        run.text()
    );
}

#[test]
fn a_dry_run_names_the_outermost_of_two_nested_git_worktrees() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r44", "implement-1210c");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let inner = wt.join(".scratch/outer/inner");
    std::fs::create_dir_all(&inner).unwrap();
    std::fs::write(wt.join(".scratch/outer/.git"), "gitdir: /elsewhere\n").unwrap();
    std::fs::write(inner.join(".git"), "gitdir: /elsewhere\n").unwrap();
    std::fs::write(inner.join("f.rs"), "x\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert_eq!(blocker_lines(&run), vec!["blocker: scratch 3 file(s): .scratch/outer/".to_string()], "{}", run.text());
}

#[test]
fn a_dry_run_names_a_live_session_as_a_blocker_and_changes_nothing() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r41", "implement-1032b");
    c.session("live", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert_eq!(blocker_lines(&run), vec![format!("blocker: live-session pid {}", me())], "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_dry_run_on_a_branch_not_yet_merged_still_names_its_blockers() {
    // The PR-up case: the worker runs the dry run before the merge, so the
    // blockers print ahead of the merged check that refuses the rest.
    let c = Cleanup::new();
    let r = c.mkfixture("r42");
    let wt = r.join(".claude/worktrees/implement-1032c");
    c.worktree_add(&r, &[s(&wt), "caneff/open-one"]);
    std::fs::write(wt.join("notes"), "unsaved\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert_eq!(blocker_lines(&run), vec!["blocker: untracked 1 file(s): notes".to_string()], "{}", run.text());
    assert!(run.has("caneff/open-one is not merged"), "{}", run.text());
}

#[test]
fn a_dry_run_that_cannot_list_worktrees_names_that_as_a_blocker() {
    // A failed listing is not "no workspace, so none".
    let c = Cleanup::new();
    // The blocker carries git's own words, not just "failed".
    let (r, _wt) = lane_workspace(&c, "r46", "implement-1032g");
    fail_worktree_list(&c, "noherdr");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    let want = format!("blocker: unreadable git worktree list failed in {}: fatal: listing refused", r.display());
    assert_eq!(blocker_lines(&run), vec![want], "{}", run.text());
}

/// A `git` that fails `worktree list` alone, so every other git call the
/// run makes still answers: a failure elsewhere would refuse the run for a
/// reason that is not the listing.
fn fail_worktree_list(c: &Cleanup, tools_dir: &str) {
    let script = format!(
        "#!/bin/sh\ncase \" $* \" in\n  *' worktree list '*) echo 'fatal: listing refused' >&2; exit 128 ;;\nesac\nexec \"{}\" \"$@\"\n",
        which("git").display()
    );
    replace_git_with(c, tools_dir, script);
}

#[test]
fn a_cleanup_that_cannot_list_worktrees_stops_naming_git() {
    // #1762: the primary checkout read as "" when the listing failed, and
    // the run went on to delete both branches with no primary to anchor on.
    let c = Cleanup::new();
    let r = c.mkfixture("r47");
    fail_worktree_list(&c, "full");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("git worktree list failed in"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/merged-one"), "the local branch was deleted:\n{}", run.text());
    let origin = c.root().join("r47.origin.git");
    assert!(c.has_branch(&origin, "caneff/merged-one"), "the remote branch was deleted:\n{}", run.text());
}

#[test]
fn a_single_branch_cleanup_lists_worktrees_once() {
    // #1767: the primary checkout, the holder, the files guard's declared
    // names, the destructive recheck and the stale report each listed for
    // themselves, so one cleanup read several snapshots of a changing tree.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r49", "implement-1767");
    let log = c.root().join("worktree-list.log");
    replace_git_with(
        &c,
        "full",
        format!(
            "#!/bin/sh\ncase \" $* \" in\n  *' worktree list '*) echo listed >> \"{}\" ;;\nesac\nexec \"{}\" \"$@\"\n",
            log.display(),
            which("git").display()
        ),
    );
    let listings = || std::fs::read_to_string(&log).unwrap_or_default().lines().count();
    let dry = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(dry.ok, "{}", dry.text());
    assert_eq!(listings(), 1, "the dry run with its blocker report listed more than once:\n{}", dry.text());
    std::fs::remove_file(&log).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert_eq!(listings(), 1, "the cleanup listed more than once:\n{}", run.text());
}

#[test]
fn a_reap_that_cannot_list_worktrees_stops_naming_git() {
    // #1762: a failed listing read as "nothing to reap" and exited 0.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r48", &["130"]);
    fail_worktree_list(&c, "full");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("git worktree list failed in"), "{}", run.text());
    assert!(r.join(".claude/worktrees/implement-130").is_dir(), "{}", run.text());
    assert!(c.has_branch(&r, "implement-130"), "{}", run.text());
}

#[test]
fn a_sweep_that_cannot_list_worktrees_stops_naming_git() {
    // C2 on #1734: a sweep row whose listing failed is a FAILED row naming
    // git's words, never one cleaned with no primary to anchor on.
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    fail_worktree_list(&c, "full");
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("git worktree list failed in"), "{}", run.text());
    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.iter().any(|r| r.starts_with("  other  caneff/ff-merged ") && r.contains(" FAILED ")), "{rows:#?}");
    assert!(c.has_branch(&other, "caneff/ff-merged"), "the local branch was deleted:\n{}", run.text());
}

#[test]
fn a_dry_run_with_nothing_blocking_says_so() {
    let c = Cleanup::new();
    let (r, _wt) = lane_workspace(&c, "r43", "implement-1032d");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(blocker_lines(&run), vec!["blockers: none".to_string()], "{}", run.text());
}

#[test]
fn quiet_prints_only_the_action_lines() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r44", "implement-1032e");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--quiet"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let lines: Vec<&str> = run.stdout.lines().collect();
    let actions = [
        "removing the linked worktree at ",
        "recorded the tip of caneff/merged-one at ",
        "deleted local branch caneff/merged-one",
        "deleting remote branch caneff/merged-one",
    ];
    assert_eq!(lines.len(), actions.len(), "{}", run.text());
    for (line, action) in lines.iter().zip(actions) {
        assert!(line.starts_with(action), "{line:?} is not {action:?}: {}", run.text());
    }
}

#[test]
fn a_directory_holding_only_nested_worktrees_is_not_stale() {
    let c = Cleanup::new();
    let (r, _wt) = lane_workspace(&c, "r45", "implement-1032f");
    let parent = r.join(".claude/worktrees/other-repo");
    c.worktree_add(&r, &["--detach", s(&parent.join("implement-9")), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.stale().iter().any(|l| l.contains("other-repo")), "{}", run.text());
    assert!(parent.join("implement-9").is_dir(), "{}", run.text());
}

#[test]
fn a_directory_holding_a_nested_worktree_and_a_leftover_is_still_stale() {
    // Only a directory holding nothing but worktrees is exempt.
    let c = Cleanup::new();
    let (r, _wt) = lane_workspace(&c, "r47", "implement-1032h");
    let parent = r.join(".claude/worktrees/other-repo");
    c.worktree_add(&r, &["--detach", s(&parent.join("implement-9")), "origin/main"]);
    std::fs::write(parent.join("leftover"), "junk\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.stale().contains(&format!("{} (not a git worktree)", parent.display())), "{}", run.text());
}
