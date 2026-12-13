//! Tests: branches still at their fork point, or with no commit of their own.

use super::*;

/// `implement-<n>` cut from the local main, which sits behind `origin/main`:
/// a freshly dispatched workspace whose base has since moved. No commit of its
/// own, so its tip is an ancestor of `origin/main` without ever having landed.
/// `forkpoint` records the key `implement-dispatch` writes.
fn fresh_workspace(c: &Cleanup, rel: &str, n: &str, forkpoint: bool) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let b = format!("implement-{n}");
    c.git_ok(&["-C", s(&r), "branch", &b, "main"]);
    if forkpoint {
        let at = c.rev(&r, &b);
        c.git_ok(&["-C", s(&r), "config", &format!("branch.{b}.forkpoint"), &at]);
    }
    let wt = r.join(".claude/worktrees").join(&b);
    c.worktree_add(&r, &[s(&wt), &b]);
    (r, wt)
}

/// One commit in `wt`, rebased onto `origin/main` and pushed there: the light
/// tier's landing.
fn land_one_commit(c: &Cleanup, wt: &std::path::Path) {
    std::fs::write(wt.join("g"), "own\n").unwrap();
    c.git_ok(&["-C", s(wt), "add", "g"]);
    c.git_ok(&["-C", s(wt), "commit", "-qm", "own"]);
    c.git_ok(&["-C", s(wt), "fetch", "-q", "origin"]);
    c.git_ok(&["-C", s(wt), "rebase", "-q", "origin/main"]);
    c.git_ok(&["-C", s(wt), "push", "-q", "origin", "HEAD:main"]);
}

#[test]
fn a_fresh_branch_at_its_fork_point_is_refused_whatever_moved_on_its_base() {
    for (tools, n) in [(Tools::NoGh, "81"), (Tools::Full, "82")] {
        let c = Cleanup::new();
        let (r, wt) = fresh_workspace(&c, &format!("f1-{n}"), n, true);
        let run = c.mc(tools, &["--repo", s(&r), &format!("implement-{n}")], &[]);
        assert_refused(&c, &r, &wt, n, &run);
    }
}

#[test]
fn reap_skips_a_fresh_branch_at_its_fork_point() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f2", "83", true);
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has(&format!("  {}  not merged, not removed", wt.display())), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-83"), "{}", run.text());
}

#[test]
fn a_light_tier_landing_one_commit_past_the_fork_point_is_cleaned_up() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f3", "84", true);
    land_one_commit(&c, &wt);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-84"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-84"), "{}", run.text());
}

#[test]
fn a_slice_with_commits_pushed_to_its_integration_branch_is_cleaned_up_with_a_fork_point_recorded() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "f4", "85");
    let fork = c.rev(&r, "spec-900");
    c.git_ok(&["-C", s(&r), "config", "branch.implement-85.forkpoint", &fork]); // as implement-dispatch records it
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "implement-85:spec-900"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-85"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-85"), "{}", run.text());
}

#[test]
fn without_a_fork_point_key_the_reflog_names_where_the_branch_started() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f5", "86", false);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-86"], &[]);
    assert_refused(&c, &r, &wt, "86", &run);
    land_one_commit(&c, &wt);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-86"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-86"), "{}", run.text());
}

#[test]
fn with_neither_a_fork_point_key_nor_a_reflog_an_ancestor_branch_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("f6");
    // caneff/ff-merged is a real fast-forward merge that the reflog test above
    // would clean; with its reflog gone nothing says where it started.
    let log = c.git_out(&["-C", s(&r), "rev-parse", "--git-path", "logs/refs/heads/caneff/ff-merged"]);
    let log = if std::path::Path::new(&log).is_absolute() { std::path::PathBuf::from(log) } else { r.join(log) };
    assert!(log.is_file(), "fixture has no reflog to remove: {}", log.display());
    std::fs::remove_file(&log).unwrap();
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "caneff/ff-merged"], &[]);
    assert!(!run.ok && c.has_branch(&r, "caneff/ff-merged"), "{}", run.text());
    assert!(run.stderr.contains("caneff/ff-merged is not merged"), "{}", run.text());
}

#[test]
fn a_refused_fresh_branch_keeps_its_idle_workers_pane() {
    // The harm: an idle worker waiting on a question had its pane closed by
    // the live guard once the ancestor test read it merged.
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f7", "87", true);
    c.set_agents(&format!(r#"[{{"name":"skills-87","pane_id":"w87:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-87"], &[]);
    assert_refused(&c, &r, &wt, "87", &run);
    assert!(!c.calls().contains("pane close"), "{}", c.calls());
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.has(&format!("  {}  not merged, not removed", wt.display())), "{}", run.text());
    assert!(!c.calls().contains("pane close"), "{}", c.calls());
}

#[test]
fn a_fork_point_key_that_is_no_sha_is_refused_not_read_as_a_moved_tip() {
    // A recorded value carrying stderr noise never equals the tip; it must
    // read as no fork point, not as "the branch moved on".
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f8", "88", true);
    let at = c.rev(&r, "implement-88");
    c.git_ok(&["-C", s(&r), "config", "branch.implement-88.forkpoint", &format!("warning: noise\n{at}")]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-88"], &[]);
    assert_refused(&c, &r, &wt, "88", &run);
}

#[test]
fn the_refusal_says_which_cause_it_hit() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "f9", "89", true);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-89"], &[]);
    assert_refused(&c, &r, &wt, "89", &run);
    assert!(run.stderr.contains("implement-89 is still at its fork point"), "{}", run.text());
    c.git_ok(&["-C", s(&r), "config", "branch.implement-89.forkpoint", "nonsense"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-89"], &[]);
    assert!(run.stderr.contains("no fork point or tip could be read for implement-89"), "{}", run.text());
}

/// The worker's first move: sync onto the moved base before any commit. `how`
/// is the git command, run in the workspace; the tip leaves its fork point
/// without a commit entry in the branch's reflog.
fn sync_without_committing(c: &Cleanup, wt: &std::path::Path, how: &[&str]) {
    c.git_ok(&["-C", s(wt), "fetch", "-q", "origin"]);
    let mut args = vec!["-C", s(wt)];
    args.extend_from_slice(how);
    c.git_ok(&args);
}

#[test]
fn a_branch_fast_forwarded_onto_its_moved_base_with_no_commit_is_refused() {
    for (i, how) in [&["merge", "-q", "--ff-only", "origin/main"][..], &["rebase", "-q", "origin/main"][..]].iter().enumerate() {
        for (forkpoint, tools) in [(true, Tools::NoGh), (false, Tools::Full)] {
            let c = Cleanup::new();
            let n = format!("9{i}{}", forkpoint as u8);
            let (r, wt) = fresh_workspace(&c, &format!("g1-{n}"), &n, forkpoint);
            sync_without_committing(&c, &wt, how);
            assert_ne!(c.rev(&r, &format!("implement-{n}")), c.rev(&r, "main"), "the sync must move the tip off the fork point");
            let run = c.mc(tools, &["--repo", s(&r), &format!("implement-{n}")], &[]);
            assert_refused(&c, &r, &wt, &n, &run);
            assert!(run.stderr.contains("no commit entry could be read in the reflog"), "{}", run.text());
        }
    }
}

#[test]
fn reap_skips_a_branch_fast_forwarded_with_no_commit_and_keeps_its_pane() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "g2", "95", true);
    sync_without_committing(&c, &wt, &["merge", "-q", "--ff-only", "origin/main"]);
    c.set_agents(&format!(r#"[{{"name":"skills-95","pane_id":"w95:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has(&format!("  {}  not merged, not removed", wt.display())), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-95"), "{}", run.text());
    assert!(!c.calls().contains("pane close"), "{}", c.calls());
}

#[test]
fn sweep_skips_a_branch_fast_forwarded_with_no_commit() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "g4", "97", true);
    sync_without_committing(&c, &wt, &["merge", "-q", "--ff-only", "origin/main"]);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&c.root()), "--yes"], &[]);
    assert!(run.stderr.contains("no commit entry could be read in the reflog of implement-97"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-97"), "{}", run.text());
}

#[test]
fn a_committed_branch_whose_reflog_is_gone_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = fresh_workspace(&c, "g3", "96", true);
    land_one_commit(&c, &wt); // committed: would clean up with its reflog
    let log = c.git_out(&["-C", s(&r), "rev-parse", "--git-path", "logs/refs/heads/implement-96"]);
    let log = if std::path::Path::new(&log).is_absolute() { std::path::PathBuf::from(log) } else { r.join(log) };
    assert!(log.is_file(), "no reflog to remove: {}", log.display());
    std::fs::remove_file(&log).unwrap();
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-96"], &[]);
    assert_refused(&c, &r, &wt, "96", &run);
    assert!(run.stderr.contains("no commit entry could be read in the reflog of implement-96"), "{}", run.text());
}
