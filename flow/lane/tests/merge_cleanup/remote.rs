//! Tests: failed, denied and hung remote operations.

use super::*;

fn git_with_ls_remote_exit(code: u8) -> String {
    format!(
        "#!/bin/bash\nfor a in \"$@\"; do [ \"$a\" = ls-remote ] && exit {code}; done\nexec \"{real}\" \"$@\"\n",
        real = which("git").display()
    )
}

#[test]
fn a_failed_remote_branch_lookup_is_a_partial_failure_not_branch_absent() {
    // `ls-remote --exit-code` exits 2 for "no such ref" and 128 for a lookup
    // that never answered (auth, unreachable origin). Read as a bool, both
    // say "origin has no branch", and the run would exit 0 with the branch
    // still on origin.
    let c = Cleanup::new();
    let r = c.mkfixture("r16");
    let origin = c.root().join("r16.origin.git");
    replace_git_with(&c, "noherdr", git_with_ls_remote_exit(128));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok, "a failed lookup must fail the run: {}", run.text());
    assert!(c.has_branch(&origin, "caneff/merged-one"), "nothing should have deleted the remote branch");
    assert!(
        run.stderr.contains("could not look up remote branch caneff/merged-one on origin; re-run: git")
            && run.stderr.contains("push origin --delete caneff/merged-one"),
        "{}",
        run.text()
    );
    assert!(!run.has("origin has no caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_remote_branch_lookup_answering_no_such_ref_still_exits_zero() {
    let c = Cleanup::new();
    let r = c.mkfixture("r17");
    replace_git_with(&c, "noherdr", git_with_ls_remote_exit(2));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("skipped the remote branch delete (origin has no caneff/merged-one)"), "{}", run.text());
}

/// A `git` that hangs on `sub` and passes everything else to the real git.
/// The sleep is a child of the wrapper, not exec'd: a bound that killed only
/// the direct child would leave it holding merge-cleanup's output pipes.
fn git_hanging_on(sub: &str) -> String {
    format!(
        "#!/bin/bash\nfor a in \"$@\"; do [ \"$a\" = {sub} ] && {{ \"{sleep}\" 60; exit 0; }}; done\nexec \"{real}\" \"$@\"\n",
        sleep = which("sleep").display(),
        real = which("git").display()
    )
}

/// The runner kills a timed-out command's process group with the `kill` on
/// PATH, as on a real machine; the fixture's PATH holds only its fakes.
fn add_kill(c: &Cleanup, tools_dir: &str) {
    std::os::unix::fs::symlink(which("kill"), c.root().join(tools_dir).join("kill")).unwrap();
}

#[test]
fn a_hung_remote_branch_lookup_is_killed_at_its_bound_and_fails_the_run() {
    // `ls-remote` hits the network, and with no bound a stalled origin hangs
    // merge-cleanup for as long as git does.
    let c = Cleanup::new();
    let r = c.mkfixture("r16");
    let origin = c.root().join("r16.origin.git");
    replace_git_with(&c, "noherdr", git_hanging_on("ls-remote"));
    add_kill(&c, "noherdr");
    let start = std::time::Instant::now();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[("LANE_REMOTE_QUERY_TIMEOUT_MS", "500")]);
    assert!(start.elapsed() < std::time::Duration::from_secs(30), "took {:?}: {}", start.elapsed(), run.text());
    assert!(!run.ok, "a lookup that never answered must fail the run: {}", run.text());
    assert!(c.has_branch(&origin, "caneff/merged-one"), "nothing should have deleted the remote branch");
    assert!(run.stderr.contains("ls-remote --exit-code --heads origin refs/heads/caneff/merged-one timed out after"), "{}", run.text());
    assert!(run.stderr.contains("could not look up remote branch caneff/merged-one on origin"), "{}", run.text());
}

#[test]
fn a_hung_step_is_killed_at_its_bound_and_fails_the_run() {
    // A step's command (here the remote delete) must be bounded, with or
    // without --quiet, or a hung push hangs merge-cleanup.
    for (i, quiet) in [false, true].into_iter().enumerate() {
        let c = Cleanup::new();
        let name = format!("r18-{i}");
        let r = c.mkfixture(&name);
        replace_git_with(&c, "noherdr", git_hanging_on("push"));
        add_kill(&c, "noherdr");
        let mut args = vec!["--repo", s(&r), "caneff/merged-one"];
        if quiet {
            args.insert(0, "--quiet");
        }
        let start = std::time::Instant::now();
        let run = c.mc(Tools::NoHerdr, &args, &[("LANE_STEP_TIMEOUT_MS", "500")]);
        assert!(start.elapsed() < std::time::Duration::from_secs(30), "quiet={quiet} took {:?}: {}", start.elapsed(), run.text());
        assert!(!run.ok, "quiet={quiet}: {}", run.text());
        assert!(run.stderr.contains("push origin --delete caneff/merged-one timed out after"), "quiet={quiet}: {}", run.text());
        assert!(run.stderr.contains("could not delete remote branch caneff/merged-one"), "quiet={quiet}: {}", run.text());
    }
}

/// A `git` that exec-replaces itself with a 60 s sleep on `sub`: the direct
/// child is the hang, so `Child::kill` alone can end it.
fn git_exec_hanging_on(sub: &str) -> String {
    format!(
        "#!/bin/bash\nfor a in \"$@\"; do [ \"$a\" = {sub} ] && exec \"{sleep}\" 60; done\nexec \"{real}\" \"$@\"\n",
        sleep = which("sleep").display(),
        real = which("git").display()
    )
}

#[test]
fn the_bound_holds_with_no_kill_on_path() {
    // The group kill runs the `kill` on PATH and its result must not be
    // discarded, or with none there the wait after it blocks unbounded. No
    // `add_kill` here: the fallback must end the direct child itself.
    for (sub, env) in [("ls-remote", "LANE_REMOTE_QUERY_TIMEOUT_MS"), ("push", "LANE_STEP_TIMEOUT_MS")] {
        let c = Cleanup::new();
        let r = c.mkfixture(&format!("r19-{sub}"));
        replace_git_with(&c, "noherdr", git_exec_hanging_on(sub));
        assert!(!c.root().join("noherdr").join("kill").exists(), "the fixture PATH must lack kill");
        let start = std::time::Instant::now();
        let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[(env, "500")]);
        assert!(start.elapsed() < std::time::Duration::from_secs(30), "{sub} took {:?}: {}", start.elapsed(), run.text());
        assert!(!run.ok, "{sub}: {}", run.text());
        assert!(run.stderr.contains("timed out after"), "{sub}: {}", run.text());
    }
}

#[test]
fn a_sweep_row_for_a_denied_remote_delete_says_so_distinctly_and_still_fails_the_run() {
    let c = Cleanup::new();
    let other = c.mkfixture("src3/other");
    c.mk_implement_branch(&other, "54");
    let origin_dir = other.parent().unwrap().join("other.origin.git");
    c.git_ok(&["-C", s(&origin_dir), "config", "receive.denyDeletes", "true"]);
    let root = other.parent().unwrap().to_path_buf();
    let run = c.mc(
        Tools::Full,
        &["--sweep", "--root", s(&root), "--yes"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(c.has_branch(&origin_dir, "implement-54"), "the denied delete should have left the remote branch");
    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.iter().any(|r| r.contains("implement-54") && r.contains("remote branch not deleted") && !r.contains("FAILED")), "{rows:#?}");
}
