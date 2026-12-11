//! Contract tests for the `merge-cleanup` binary, against scratch origins and
//! clones and the fake `gh`/`herdr` from `lane-fake`.

mod support;
use support::cleanup::{spawn, which, write_executable, Cleanup, Tools};

fn s(p: &std::path::Path) -> &str {
    p.to_str().unwrap()
}

#[test]
fn dry_run_leaves_branch_and_head_untouched() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let before = c.rev(&r, "HEAD");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(c.has_branch(&r, "caneff/merged-one"));
    assert_eq!(c.rev(&r, "HEAD"), before);
}

#[test]
fn an_unmerged_branch_is_refused_and_force_cleans_it() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(!run.ok && run.stderr.contains("caneff/open-one is not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/open-one"));

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(run.ok && run.has("--force: skipping the merged check for caneff/open-one"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/open-one"));
}

#[test]
fn a_branch_with_commits_past_its_merged_prs_head_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-then-more"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/merged-then-more"));
}

#[test]
fn the_default_branch_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "main"], &[]);
    assert!(!run.ok && run.stderr.contains("merge-cleanup: refusing to delete the default branch main"), "{}", run.text());
    assert!(c.has_branch(&r, "main"));
}

#[test]
fn a_fast_forward_merge_is_deleted_with_d() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged"], &[]);
    assert!(run.ok && run.has("deleted local branch caneff/ff-merged"), "{}", run.text());
    assert!(!run.has("-D"), "{}", run.text());
}

#[test]
fn the_full_run_deletes_both_branches_and_fast_forwards() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
    let origin = c.root().join("r1.origin.git");
    assert!(!c.has_branch(&origin, "caneff/merged-one"), "remote branch survived");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"), "main not fast-forwarded");
    assert!(run.has("fast-forwarding main in"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--force"], &[]);
    assert!(run.has("skipped the local branch delete (no local caneff/merged-one)"), "{}", run.text());
    assert!(run.has("skipped the remote branch delete (origin has no caneff/merged-one)"), "{}", run.text());
}

#[test]
fn the_deleted_tip_is_recorded_under_refs_deleted_keyed_by_its_short_sha() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let tip = c.rev(&r, "caneff/merged-one");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok, "{}", run.text());
    let record = format!("refs/deleted/caneff/merged-one@{short}");
    assert_eq!(c.rev(&r, &record), tip);
    let line = format!("recorded the tip of caneff/merged-one at {record} (git branch caneff/merged-one {record} restores it)");
    assert!(run.stdout.contains(&line), "{}", run.text());
}

fn deleted_records(c: &Cleanup, repo: &std::path::Path) -> Vec<String> {
    c.git_out(&["-C", s(repo), "for-each-ref", "--format=%(refname) %(objectname)", "refs/deleted/"]).lines().map(str::to_string).collect()
}

#[test]
fn nested_branch_names_do_not_collide_under_refs_deleted() {
    // #737: git cannot hold refs/deleted/foo and refs/deleted/foo/bar at once.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    c.git_ok(&["-C", s(&r), "branch", "foo", "caneff/local-only"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "foo", "--force"], &[]);
    assert!(run.ok && !c.has_branch(&r, "foo"), "{}", run.text());
    c.git_ok(&["-C", s(&r), "branch", "foo/bar", "caneff/open-one"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "foo/bar", "--force"], &[]);
    assert!(run.ok && !c.has_branch(&r, "foo/bar"), "{}", run.text());
    let records = deleted_records(&c, &r);
    assert_eq!(records.len(), 2, "{records:?}");
    assert!(records.iter().any(|l| l.starts_with("refs/deleted/foo@") && l.ends_with(&c.rev(&r, "caneff/local-only"))), "{records:?}");
    assert!(records.iter().any(|l| l.starts_with("refs/deleted/foo/bar@") && l.ends_with(&c.rev(&r, "caneff/open-one"))), "{records:?}");
}

#[test]
fn deleting_a_branch_name_twice_keeps_both_tips() {
    // The second delete of a name must not overwrite the first record.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    for tip in ["caneff/local-only", "caneff/open-one"] {
        c.git_ok(&["-C", s(&r), "branch", "again", tip]);
        let run = c.mc(Tools::Full, &["--repo", s(&r), "again", "--force"], &[]);
        assert!(run.ok && !c.has_branch(&r, "again"), "{}", run.text());
    }
    let shas: Vec<String> = deleted_records(&c, &r).iter().map(|l| l.rsplit(' ').next().unwrap().to_string()).collect();
    let mut want = vec![c.rev(&r, "caneff/local-only"), c.rev(&r, "caneff/open-one")];
    let mut got = shas.clone();
    want.sort();
    got.sort();
    assert_eq!(got, want);
}

#[test]
fn a_record_that_cannot_be_written_says_so_and_keeps_the_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", "caneff/local-only"]);
    let lock = r.join(format!(".git/refs/deleted/caneff/local-only@{short}.lock"));
    std::fs::create_dir_all(lock.parent().unwrap()).unwrap();
    std::fs::write(&lock, "").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/local-only", "--force"], &[]);
    let want = format!("merge-cleanup: could not record the tip of caneff/local-only at refs/deleted/caneff/local-only@{short}, so it was not deleted: ");
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/local-only"));
}

#[test]
fn a_branch_git_calls_unmerged_falls_back_to_capital_d() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/local-only", "--force"], &[]);
    assert!(run.ok && run.has("with -D"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/local-only"));
}

#[test]
fn pr_flag_resolves_to_the_head_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--pr", "7"], &[]);
    assert!(run.ok && run.has("PR #7 is caneff/merged-one"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_pr_url_resolves_to_the_head_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r3");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "https://github.com/caneff/agent-skills/pull/7"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_bare_number_is_a_pr_and_a_number_with_letters_is_a_branch() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "8"], &[]);
    assert!(!run.ok && run.stderr.contains("merge-cleanup: could not read PR #8"), "{}", run.text());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "8x"], &[]);
    assert!(!run.ok && run.stderr.contains("8x is not merged"), "{}", run.text());
}

#[test]
fn without_gh_an_ancestor_branch_is_cleaned_and_a_squash_is_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r4");
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "caneff/ff-merged"], &[]);
    assert!(run.ok && !c.has_branch(&r, "caneff/ff-merged"), "{}", run.text());
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_closed_tickets_in_progress_label_and_assignee_are_cleared() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5");
    c.mk_implement_branch(&r, "42");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-42"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #42's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 42"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
}

#[test]
fn every_actual_assignee_is_removed_not_just_the_callers_own_login() {
    // `--remove-assignee @me` clears only the identity running cleanup, so a
    // ticket reassigned to someone else kept its assignee. Read the issue's
    // real assignees and remove those.
    let c = Cleanup::new();
    let r = c.mkfixture("r10");
    c.mk_implement_branch(&r, "47");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-47"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "alice,bob")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("--remove-assignee alice,bob"), "{}", c.calls());
    assert!(!c.calls().contains("@me"), "{}", c.calls());
}

#[test]
fn a_closed_ticket_with_no_assignee_only_removes_the_label() {
    let c = Cleanup::new();
    let r = c.mkfixture("r11");
    c.mk_implement_branch(&r, "48");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-48"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "")]);
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 48 --repo") && c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(!c.calls().contains("--remove-assignee"), "{}", c.calls());
}

#[test]
fn a_failed_edit_exits_non_zero_and_names_the_exact_command_to_re_run() {
    // The edit's result must not be discarded: an API failure after the
    // branch and worktree are already gone would report success with no way
    // to repair the claim later. The caller must see non-zero, with a message
    // distinguishing "git cleanup completed" from "claim clearing failed,
    // re-run this".
    let c = Cleanup::new();
    let r = c.mkfixture("r12");
    c.mk_implement_branch(&r, "49");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-49"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "49")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-49"), "{}", run.text());
    assert!(
        run.stderr.contains("git cleanup completed, but could not clear #49's in-progress label and assignee"),
        "{}",
        run.text()
    );
    assert!(
        run.stderr.contains("re-run: gh issue edit 49 --repo") && run.stderr.contains("--remove-label in-progress --remove-assignee caneff"),
        "{}",
        run.text()
    );
}

#[test]
fn a_failed_claim_clear_still_reports_stale_siblings() {
    // Folding the claim-clear failure into cleanup_branch's own bool would
    // make `ok` mean "either step failed", which silently skips the stale
    // report on a run whose git cleanup fully succeeded.
    let c = Cleanup::new();
    let r = c.mkfixture("r13");
    c.mk_implement_branch(&r, "50");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-50"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "50")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-50"), "{}", run.text());
    assert!(run.stale().contains(&wts.join("agent-old").display().to_string()), "{}", run.text());
}

#[test]
fn a_sweep_row_for_a_claim_clear_failure_says_so_distinctly_and_still_fails_the_run() {
    // The sweep table must not map this case to "FAILED", which reads as "the
    // branch survived" — exactly what the stderr line exists to rule out. A
    // branch git fully cleaned gets its own verdict, not the one used for a
    // branch that is still there.
    let c = Cleanup::new();
    let other = c.mkfixture("src2/other");
    c.mk_implement_branch(&other, "51");
    let root = other.parent().unwrap().to_path_buf();
    let run = c.mc(
        Tools::Full,
        &["--sweep", "--root", s(&root), "--yes"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "51")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(!c.has_branch(&other, "implement-51"), "{}", run.text());
    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.iter().any(|r| r.contains("implement-51") && r.contains("claim not cleared") && !r.contains("FAILED")), "{rows:#?}");
}

#[test]
fn a_denied_remote_delete_is_reported_non_success_but_still_clears_the_claim() {
    // `step()`'s result on `git push origin --delete` must not be discarded:
    // a denied delete (branch protection, a race) would leave the remote
    // branch alive while merge-cleanup still exited 0 and told an operator
    // "git cleanup completed" on a run where it hadn't. The PR merged either
    // way, so the claim still clears.
    let c = Cleanup::new();
    let r = c.mkfixture("r14");
    c.mk_implement_branch(&r, "52");
    let origin = c.root().join("r14.origin.git");
    c.git_ok(&["-C", s(&origin), "config", "receive.denyDeletes", "true"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-52"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(c.has_branch(&origin, "implement-52"), "the denied delete should have left the remote branch");
    assert!(
        run.stderr.contains("could not delete remote branch implement-52; re-run: git")
            && run.stderr.contains("push origin --delete implement-52"),
        "{}",
        run.text()
    );
    assert!(c.calls().contains("gh issue edit 52") && c.calls().contains("--remove-label in-progress"), "{}", c.calls());
}

#[test]
fn a_denied_remote_delete_changes_the_claim_clear_failure_wording() {
    // The claim-clear failure message must not unconditionally say "git
    // cleanup completed": that is false when the remote delete also failed,
    // and an operator reading it would think only the label needed a re-run,
    // missing the branch still on origin.
    let c = Cleanup::new();
    let r = c.mkfixture("r15");
    c.mk_implement_branch(&r, "53");
    let origin = c.root().join("r15.origin.git");
    c.git_ok(&["-C", s(&origin), "config", "receive.denyDeletes", "true"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-53"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_ISSUE_EDIT_FAIL", "53")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(
        run.stderr.contains(
            "git cleanup did not fully complete (the remote branch delete also failed), but could not clear #53's in-progress label and assignee"
        ),
        "{}",
        run.text()
    );
    assert!(!run.stderr.contains("git cleanup completed, but could not clear #53"), "{}", run.text());
}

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
    assert!(run.stderr.contains("ls-remote --exit-code --heads origin caneff/merged-one timed out after"), "{}", run.text());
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

#[test]
fn every_ticket_the_merged_pr_closes_has_its_claim_cleared() {
    // A clump lands as one PR closing several tickets. Every one is cleared,
    // not only the branch's own ticket; otherwise the rest keep a stale
    // in-progress label and assignee that someone clears by hand.
    let c = Cleanup::new();
    let r = c.mkfixture("r20");
    c.mk_implement_branch(&r, "60");
    c.record_pr_closes("7", &["60", "61", "62"]);
    let closed = ("CLOSED\tin-progress\tcaneff", "");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-60"],
        &[("GH_ISSUE_60", closed.0), ("GH_ISSUE_61", closed.0), ("GH_ISSUE_62", closed.0), ("GH_STATE", closed.1)],
    );
    assert!(run.ok, "{}", run.text());
    for n in ["60", "61", "62"] {
        assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "#{n} was not cleared: {}", c.calls());
        assert!(run.has(&format!("clearing #{n}'s in-progress label and assignee")), "{}", run.text());
    }
    assert!(run.has("cleared #60, #61, #62"), "{}", run.text());
}

#[test]
fn a_clump_with_mixed_width_ticket_numbers_sorts_shorter_before_longer() {
    // #983: the comment on the sort claims length-then-text is why the keys
    // are digit strings, but no fixture had mixed widths to prove it. "10"
    // sorts before "9" lexicographically; a plain `tickets.sort()` would
    // report "cleared #10, #9" here. Named for what the sort actually does
    // (shorter before longer, then lexicographic within a width) rather than
    // "ascending numeric order", which it only equals for digit strings
    // without leading zeros.
    let c = Cleanup::new();
    let r = c.mkfixture("r20c");
    c.mk_implement_branch(&r, "9");
    c.record_pr_closes("7", &["9", "10"]);
    let closed = ("CLOSED\tin-progress\tcaneff", "");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-9"],
        &[("GH_ISSUE_9", closed.0), ("GH_ISSUE_10", closed.0), ("GH_STATE", closed.1)],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("cleared #9, #10"), "{}", run.text());
}

#[test]
fn a_branch_number_too_long_for_a_u64_still_has_its_claim_cleared() {
    // #903: the ticket set is digit strings, not parsed numbers, because
    // merge-cleanup reads an existing branch name and must not drop it.
    // 23 digits: past u64::MAX (20 digits, 18446744073709551615).
    let n = "12345678901234567890123";
    let c = Cleanup::new();
    let r = c.mkfixture("r20b");
    c.mk_implement_branch(&r, n);
    let key = format!("GH_ISSUE_{n}");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), &format!("implement-{n}")],
        &[(key.as_str(), "CLOSED\tin-progress\tcaneff"), ("GH_STATE", "")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has(&format!("clearing #{n}'s in-progress label and assignee")), "{}", run.text());
    assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "{}", c.calls());
}

#[test]
fn a_clump_ticket_in_another_repo_is_never_edited() {
    // closingIssuesReferences can name an issue in another repo, and every
    // edit here goes out with this repo's --repo: editing that number here
    // would hit an unrelated issue that happens to share it.
    let c = Cleanup::new();
    let r = c.mkfixture("r21");
    c.mk_implement_branch(&r, "63");
    c.record_pr_closes("7", &["63", "caneff/elsewhere#64"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-63"],
        &[("GH_ISSUE_63", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_64", "CLOSED\tin-progress\tcaneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 63 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 64"), "{}", c.calls());
    // Named, not silently dropped: a claim this run leaves alone has to say so.
    assert!(run.has("skipped clearing caneff/elsewhere#64 (another repo"), "{}", run.text());
}

#[test]
fn a_clump_ticket_still_open_is_left_alone_while_its_siblings_clear() {
    let c = Cleanup::new();
    let r = c.mkfixture("r22");
    c.mk_implement_branch(&r, "65");
    c.record_pr_closes("7", &["65", "66"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-65"],
        &[("GH_ISSUE_65", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_66", "OPEN\tin-progress\tcaneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 65 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 66"), "{}", c.calls());
}

#[test]
fn one_clump_tickets_failed_edit_fails_the_run_and_names_only_that_ticket() {
    let c = Cleanup::new();
    let r = c.mkfixture("r23");
    c.mk_implement_branch(&r, "67");
    c.record_pr_closes("7", &["67", "68"]);
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-67"],
        &[("GH_ISSUE_67", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_68", "CLOSED\tin-progress\tcaneff"), ("GH_ISSUE_EDIT_FAIL", "68")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("could not clear #68's in-progress label and assignee"), "{}", run.text());
    assert!(!run.stderr.contains("could not clear #67"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 67 --repo"), "the sibling still clears: {}", c.calls());
}

#[test]
fn a_failed_pr_list_fails_the_run_instead_of_reading_as_a_pr_that_closed_nothing() {
    // The clump's list could not be read, so the run does not get to say it
    // cleared the clump: an empty answer and a failed one must not look the
    // same, or the siblings stay claimed under a success report.
    let c = Cleanup::new();
    let r = c.mkfixture("r25");
    c.mk_implement_branch(&r, "70");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-70"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", "fail")],
    );
    assert!(!run.ok, "a failed lookup must fail the run: {}", run.text());
    assert!(run.stderr.contains("could not read which tickets PR #7 closes (gh pr view failed)"), "{}", run.text());
    assert!(run.stderr.contains("re-run: gh pr view 7 --repo"), "the message names the read to redo: {}", run.text());
    // The branch's own ticket is still known, so it still clears.
    assert!(c.calls().contains("gh issue edit 70 --repo"), "{}", c.calls());
}

#[test]
fn an_unparseable_pr_list_answer_fails_the_run_too() {
    // Worse than a transient: a non-JSON answer is not retried into
    // correctness by anything else in the run.
    let c = Cleanup::new();
    let r = c.mkfixture("r26");
    c.mk_implement_branch(&r, "71");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-71"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", "garbage")],
    );
    assert!(!run.ok, "{}", run.text());
    assert!(run.stderr.contains("answered something that is not JSON"), "{}", run.text());
}

#[test]
fn only_the_pr_that_landed_this_tip_decides_the_clump_not_every_pr_the_branch_name_ever_had() {
    // Branch names are reused. Unioning every merged PR on the name strips
    // labels and assignees off issues that belonged to an earlier landing —
    // tickets this run has no business unclaiming.
    let c = Cleanup::new();
    let r = c.mkfixture("r27");
    c.mk_implement_branch(&r, "72");
    // PR 7 is this landing, at the branch tip; PR 8 was an older landing on
    // the same name, at a sha this branch has moved past.
    c.record_pr_heads(&r, "implement-72", &[("8", "main"), ("7", "implement-72")]);
    c.record_pr_closes("7", &["72", "73"]);
    c.record_pr_closes("8", &["80", "81"]);
    let closed = "CLOSED\tin-progress\tcaneff";
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-72"],
        &[("GH_ISSUE_72", closed), ("GH_ISSUE_73", closed), ("GH_ISSUE_80", closed), ("GH_ISSUE_81", closed)],
    );
    assert!(run.ok, "{}", run.text());
    for n in ["72", "73"] {
        assert!(c.calls().contains(&format!("gh issue edit {n} --repo")), "this landing's #{n} was not cleared: {}", c.calls());
    }
    for n in ["80", "81"] {
        assert!(!c.calls().contains(&format!("gh issue edit {n}")), "an older landing's #{n} was cleared: {}", c.calls());
    }
}

#[test]
fn a_wrong_shape_pr_answer_fails_the_run_like_an_unparseable_one() {
    // Valid JSON of the wrong shape is the same defect as no JSON at all:
    // read as "closes nothing", it clears the branch ticket, reports success
    // and leaves the clump claimed.
    for (scenario, want) in [("wrong-shape", "no closingIssuesReferences array"), ("no-number", "a closing reference has no issue number")] {
        let c = Cleanup::new();
        let r = c.mkfixture(&format!("r28-{scenario}"));
        c.mk_implement_branch(&r, "74");
        let run = c.mc(
            Tools::Full,
            &["--repo", s(&r), "implement-74"],
            &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff"), ("GH_PR_CLOSES_FAIL", scenario)],
        );
        assert!(!run.ok, "{scenario}: {}", run.text());
        assert!(run.stderr.contains(want), "{scenario}: {}", run.text());
    }
}

#[test]
fn a_pr_that_closes_nothing_still_clears_the_branchs_own_ticket() {
    // A one-ticket PR whose closing reference never registered, and the
    // --force path where no merged PR was read at all: the branch name is
    // still the ticket.
    let c = Cleanup::new();
    let r = c.mkfixture("r24");
    c.mk_implement_branch(&r, "69");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-69"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 69 --repo"), "{}", c.calls());
    assert!(
        !run.stdout.lines().any(|l| l.starts_with("cleared ")),
        "one ticket reports as it always did, with no clump summary line: {}",
        run.text()
    );
}

#[test]
fn an_open_tickets_label_and_assignee_are_left_alone() {
    let c = Cleanup::new();
    let r = c.mkfixture("r6");
    c.mk_implement_branch(&r, "43");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-43"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #43"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 43"), "{}", c.calls());
}

#[test]
fn a_closed_ticket_with_no_in_progress_label_is_left_alone() {
    // Already cleared, or never carried the label: nothing to remove, and
    // nothing for `gh issue edit` to error on over an undefined label.
    let c = Cleanup::new();
    let r = c.mkfixture("r7");
    c.mk_implement_branch(&r, "44");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-44"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "bug")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #44"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 44"), "{}", c.calls());
}

#[test]
fn a_failed_issue_read_is_reported_not_swallowed() {
    // GH_STATE unset is the fake's "no issue" failure, not an open issue —
    // the two must not look the same, or a real gh outage silently leaves the
    // stale claim in place.
    let c = Cleanup::new();
    let r = c.mkfixture("r8");
    c.mk_implement_branch(&r, "45");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-45"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("skipped clearing #45's in-progress label and assignee (gh issue view failed)"), "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 45"), "{}", c.calls());
}

#[test]
fn a_closed_specs_claim_is_cleared_when_its_integration_branch_is_cleaned_up() {
    // #1814: spec-<p> is the integration branch; its closed spec issue kept
    // `in-progress` after the cleanup deleted the branch.
    let c = Cleanup::new();
    let r = c.mkfixture("r5s");
    c.mk_integration_branch(&r, "1729");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "spec-1729"],
        &[("GH_STATE", "CLOSED"), ("GH_LABELS", "spec,in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #1729's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 1729"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress"), "{}", c.calls());
    assert!(c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
}

#[test]
fn an_open_specs_claim_survives_its_integration_branch_cleanup() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5o");
    c.mk_integration_branch(&r, "1730");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "spec-1730"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "spec,in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}

#[test]
fn a_spec_prefixed_branch_with_a_non_numeric_suffix_clears_no_claim() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5n");
    c.mk_integration_branch(&r, "1729-rework");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "spec-1729-rework"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #"), "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}

#[test]
fn an_integration_branchs_ticket_is_never_cleared() {
    let c = Cleanup::new();
    let r = c.mkfixture("r9");
    c.mk_implement_branch(&r, "spec-46");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-spec-46"], &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("clearing #"), "{}", run.text());
    assert!(!c.calls().contains("issue edit"), "{}", c.calls());
}

#[test]
fn help_prints_the_header_and_exits_zero() {
    let c = Cleanup::new();
    let run = c.mc(Tools::Full, &["--help"], &[]);
    assert!(run.ok);
    assert!(run.stdout.starts_with("The tail the controller runs after squash-merging a worker's PR"), "{}", run.stdout);
    assert!(run.stdout.contains("  merge-cleanup --sweep [--root <dir>] [--yes] [--dry-run]\n"), "{}", run.stdout);
    assert!(run.stdout.contains("`git branch <branch> refs/deleted/<branch>@<short sha>` restores."), "{}", run.stdout);
    assert!(run.stdout.contains("  merge-cleanup [--repo <path>] <branch|PR number|PR URL> [--force] [--discard] [--keep-e2e-artifacts] [--unlock-agent <id>] [--dry-run] [--quiet]\n"), "{}", run.stdout);
    assert!(run.stdout.contains("--discard removes it anyway"), "{}", run.stdout);
    assert!(run.stdout.contains(".scratch/ is evidence only until the branch lands"), "{}", run.stdout);
    assert!(run.stdout.contains("printed as cache file(s), distinct\nfrom the ignored file(s) count above"), "{}", run.stdout);
}

#[test]
fn help_states_the_cache_exemption_as_a_conjunction() {
    // The help names one way in, not two: `is_cache` needs both a name in
    // CACHE_DIRS and — when that component is not the entry — a `*`
    // .gitignore on it.
    let c = Cleanup::new();
    let run = c.mc(Tools::Full, &["--help"], &[]);
    assert!(run.ok);
    let flat = run.stdout.split_whitespace().collect::<Vec<_>>().join(" ");
    assert!(!flat.contains("or inside one whose own .gitignore is `*`"), "{flat}");
    // The name list is built from CACHE_DIRS, so this pins the sentence to
    // the const: a name added or dropped there changes it and reddens this.
    assert!(!flat.contains("{cache_names}"), "{flat}");
    let sentence = "named node_modules, __pycache__, target, .venv, .pytest_cache, .ruff_cache, .mypy_cache, .hypothesis or .pants.d and,";
    assert!(flat.contains(sentence), "{flat}");
    assert!(flat.contains("Both are required"), "{flat}");
    assert!(flat.contains("a `*` .gitignore alone makes nothing a cache"), "{flat}");
}

#[test]
fn a_star_gitignore_alone_does_not_make_an_ignored_directory_a_cache() {
    // The rule the help states: a directory not named in CACHE_DIRS that
    // ignores itself wholly is still work.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r31", "implement-31");
    std::fs::create_dir_all(wt.join("build")).unwrap();
    std::fs::write(wt.join("build/.gitignore"), "*\n").unwrap();
    std::fs::write(wt.join("build/out.bin"), "evidence\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("ignored file(s) would be lost"), "{}", run.text());
    assert!(wt.join("build/out.bin").is_file(), "{}", run.text());
}

#[test]
fn argument_refusals_exit_one_with_their_message() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let cases: &[(&[&str], &str)] = &[
        (&["--bogus"], "merge-cleanup: unknown flag: --bogus"),
        (&["--repo", s(&r), "a", "b"], "merge-cleanup: one branch at a time"),
        (&["--repo", s(&r)], "merge-cleanup: name a branch, a PR number or URL, or pass --sweep"),
        (&["--repo", "/nonexistent-repo", "x"], "merge-cleanup: not a git repo: /nonexistent-repo"),
        (&["--sweep", "x"], "merge-cleanup: --sweep takes no branch or PR"),
        (&["--sweep", "--root", "/nonexistent-root"], "merge-cleanup: no such root: /nonexistent-root"),
    ];
    for (args, want) in cases {
        let run = c.mc(Tools::Full, args, &[]);
        assert!(!run.ok && run.stderr.trim_end() == *want, "{args:?}: {}", run.text());
    }
}

#[test]
fn without_herdr_the_linked_worktree_is_removed_and_the_skip_reported() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5");
    let wt = c.root().join("r5-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !c.has_branch(&r, "caneff/merged-one") && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("removing the linked worktree at {}", wt.display())), "{}", run.text());
    assert!(run.has("skipped the herdr agent check (herdr is not on PATH)"), "{}", run.text());
    assert!(run.has("skipped the herdr workspace close (herdr is not on PATH)"), "{}", run.text());
}

/// Swap the fixture's `<tools_dir>/git` stub for a wrapper script, so a test
/// can make one git subcommand answer differently and pass the rest through.
fn replace_git_with(c: &Cleanup, tools_dir: &str, script: String) {
    let git = c.root().join(tools_dir).join("git");
    std::fs::remove_file(&git).unwrap();
    write_executable(&git, &script);
}

fn worker_record(workspace: &std::path::Path, branch: &str) -> lane::workers::WorkerRecord {
    lane::workers::WorkerRecord {
        agent: "a".into(),
        tickets: vec!["1".into()],
        branch: branch.into(),
        workspace: workspace.display().to_string(),
        repo: "caneff/r5b".into(),
        cleanup: "cd x && merge-cleanup y --repo x".into(),
        chris_merges: false,
        dispatched_at: "".into(),
        proc_start: "1234567".into(),
    }
}

#[test]
fn a_removed_worktree_clears_its_worker_record_and_leaves_an_unrelated_one() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5b");
    let wt = c.root().join("r5b-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);

    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();
    let elsewhere = c.root().join("elsewhere-wt");
    lane::workers::append(&c.home(), "222", &worker_record(&elsewhere, "caneff/other")).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("cleared the controller's worker record for {}", wt.display())), "{}", run.text());
    assert!(lane::workers::read(&c.home(), "111").is_empty(), "the removed workspace's record should be gone");
    assert_eq!(lane::workers::read(&c.home(), "222").len(), 1, "an unrelated controller's record must survive");
}

/// The kill-mid-rewrite witness must cover `remove_workspace` too, not only
/// controller-adopt's removal: it publishes the same sidecar, so a death
/// halfway through its rewrite must leave that sidecar in its old or its new
/// version, the controller's other worker still readable.
#[test]
fn a_merge_cleanup_killed_mid_rewrite_of_the_sidecar_loses_none_of_its_other_records() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5b");
    let wt = c.root().join("r5b-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let ours = worker_record(&wt, "caneff/merged-one");
    let other = worker_record(&c.root().join("elsewhere-wt"), "caneff/other");
    lane::workers::append(&c.home(), "111", &ours).unwrap();
    lane::workers::append(&c.home(), "111", &other).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[("LANE_SIDECAR_ABORT_MID_WRITE", "111.workers.jsonl")]);
    assert!(!run.ok, "merge-cleanup must die at the failpoint: {}", run.text());
    assert!(!run.has("cleared the controller's worker record"), "it died after the rewrite, not in it: {}", run.text());
    // The half-written temp file is what only a death inside publish leaves;
    // an exit before the rewrite, or after it, leaves none.
    let sessions = c.home().join(".claude/sessions");
    let temps: Vec<_> = std::fs::read_dir(&sessions).unwrap().filter_map(Result::ok).filter(|e| e.file_name().to_string_lossy().ends_with(".tmp")).collect();
    assert_eq!(temps.len(), 1, "expected the failpoint's half-written temp file in {sessions:?}");
    let left = lane::workers::read(&c.home(), "111");
    assert!(left == vec![ours, other.clone()] || left == vec![other], "the sidecar is its old or its new version: {left:?}");
}

/// #1087: `implement-dispatch` records the canonical spelling of a workspace,
/// so `merge-cleanup` must canonicalize the spelling `git worktree list`
/// gives it before matching. Current git already prints the resolved path,
/// so this test puts a `git` on PATH that prints the worktree through a
/// symlink instead, as an older git or an unresolved `.git/worktrees` entry
/// would; only a merge-cleanup that calls the helper still finds the record.
#[test]
fn a_worktree_listed_through_a_symlink_still_clears_its_canonically_spelled_record() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5d");
    let wt = c.root().join("r5d-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    let link = c.root().join("r5d-wt-link");
    std::os::unix::fs::symlink(&wt, &link).unwrap();
    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();

    replace_git_with(
        &c,
        "noherdr",
        format!(
            "#!/bin/bash\nfrom='{from}'\nto='{to}'\nif [[ \"$*\" == *\"worktree list\"* ]]; then\n  \"{real}\" \"$@\" | while IFS= read -r l; do echo \"${{l//\"$from\"/\"$to\"}}\"; done\nelse\n  exec \"{real}\" \"$@\"\nfi\n",
            real = which("git").display(),
            from = wt.display(),
            to = link.display(),
        ),
    );

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(lane::workers::read(&c.home(), "111").is_empty(), "the record should be cleared: {}", run.text());
}

#[test]
fn a_dry_run_removal_leaves_the_worker_record_in_place() {
    let c = Cleanup::new();
    let r = c.mkfixture("r5c");
    let wt = c.root().join("r5c-wt");
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    lane::workers::append(&c.home(), "111", &worker_record(&wt, "caneff/merged-one")).unwrap();

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.exists(), "{}", run.text());
    assert!(!run.has("cleared the controller's worker record"), "{}", run.text());
    assert_eq!(lane::workers::read(&c.home(), "111").len(), 1, "a dry run must not touch the record");
}

/// A workspace at the lane's own path holding the merged branch.
fn lane_workspace(c: &Cleanup, rel: &str, name: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let wt = r.join(".claude/worktrees").join(name);
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    (r, wt)
}

fn me() -> u32 {
    std::process::id()
}

/// This test process's own `/proc` starttime, for a registry fixture whose
/// pid is `me()` to read as live (`live_in` checks `procStart` matches).
fn me_start() -> String {
    lane::proc_info::read_stat(me() as i32).unwrap().start
}

#[test]
fn a_live_registry_pid_in_the_workspace_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    c.session("live", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — a live session is in it: pid {}", wt.display(), me());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_herdr_agent_in_the_workspace_with_no_status_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    c.set_agents(&format!(r#"[{{"name":"skills-1","pane_id":"w2:p1","cwd":"{}"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("a live session is in it: herdr agent skills-1 (w2:p1)"), "{}", run.text());
    assert!(wt.is_dir());
}

#[test]
fn a_herdr_that_cannot_list_its_agents_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("HERDR_FAIL", "1")]);
    let want = format!("merge-cleanup: refusing to remove {} — herdr agent list failed", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir());
}

/// The siblings: an idle leftover, one with work ahead of main, one with a
/// live session, one dirty, one holding only ignored files, a folder git no
/// longer tracks, plus a live pid and a herdr agent in a path that merely
/// starts with the workspace's, and a crashed session's registry file.
fn with_siblings(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path) -> std::path::PathBuf {
    let wts = r.join(".claude/worktrees");
    c.worktree_add(r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    c.worktree_add(r, &["-b", "ahead", s(&wts.join("agent-ahead")), "origin/main"]);
    std::fs::write(wts.join("agent-ahead/f"), "one\nahead\n").unwrap();
    c.git_ok(&["-C", s(&wts.join("agent-ahead")), "commit", "-qam", "ahead"]);
    c.worktree_add(r, &["--detach", s(&wts.join("agent-live")), "origin/main"]);
    c.worktree_add(r, &["--detach", s(&wts.join("agent-dirty")), "origin/main"]);
    std::fs::write(wts.join("agent-dirty/notes"), "unsaved\n").unwrap();
    std::fs::write(r.join(".git/info/exclude"), "scratch/\n").unwrap();
    c.worktree_add(r, &["--detach", s(&wts.join("agent-ignored")), "origin/main"]);
    std::fs::create_dir(wts.join("agent-ignored/scratch")).unwrap();
    std::fs::write(wts.join("agent-ignored/scratch/log"), "evidence\n").unwrap();
    c.session("sibling", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wts.join("agent-live").display(), me_start()));
    c.session("prefix", &format!(r#"{{"pid":{},"cwd":"{}0","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(r#"[{{"name":"skills-10","pane_id":"w3:p1","cwd":"{}0"}}]"#, wt.display()));
    std::fs::create_dir(wts.join("agent-orphan")).unwrap();
    std::fs::write(wts.join("agent-orphan/f"), "leftover\n").unwrap();
    let mut child = spawn(&mut std::process::Command::new("true")).unwrap();
    let dead = child.id();
    child.wait().unwrap();
    c.session("dead", &format!(r#"{{"pid":{dead},"cwd":"{}"}}"#, wt.display()));
    c.set_workspaces_at(&[("w1", r), ("w9", wt)]);
    wts
}

#[test]
fn dry_run_finds_the_herdr_workspace_but_does_not_close_it() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    with_siblings(&c, &r, &wt);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.is_dir(), "{}", run.text());
    assert!(c.calls().contains("herdr workspace list") && !c.calls().contains("workspace close"), "{}", c.calls());
    assert!(run.has("would closing herdr workspace w9: herdr workspace close w9"), "{}", run.text());
}

#[test]
fn a_dead_pid_and_sessions_elsewhere_do_not_block_and_stale_siblings_are_listed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r6", "implement-1");
    let wts = with_siblings(&c, &r, &wt);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    let calls = c.calls();
    assert!(calls.lines().any(|l| l == "herdr workspace close w9") && !calls.contains("close w1"), "{calls}");
    let stale_at = run.line_of("stale, not removed").expect("no stale report");
    assert!(run.line_of("closing herdr workspace w9").unwrap() > stale_at, "{}", run.text());

    let want = vec![wts.join("agent-old").display().to_string(), format!("{} (not a git worktree)", wts.join("agent-orphan").display())];
    assert_eq!(run.stale(), want, "{}", run.text());
    for d in ["agent-old", "agent-ahead", "agent-live", "agent-orphan"] {
        assert!(wts.join(d).is_dir(), "{d} was removed");
    }
}

#[test]
fn a_failed_worktree_removal_leaves_the_herdr_workspace_open() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r7", "implement-2");
    c.git_ok(&["-C", s(&r), "worktree", "lock", s(&wt)]);
    c.set_workspaces_at(&[("w5", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && wt.is_dir(), "{}", run.text());
    assert!(!c.calls().contains("workspace close"), "{}", c.calls());
}

/// The reason Claude Code gives the lock on a subagent's isolation worktree.
fn lock_as(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path, reason: &str) {
    c.git_ok(&["-C", s(r), "worktree", "lock", "--reason", reason, s(wt)]);
}

#[test]
fn unlock_agent_unlocks_and_removes_the_worktree_that_agent_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400a", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 2705204 start 1)");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

/// The lock's reason as git lists it, `None` for an unlocked worktree.
fn lock_of(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path) -> Option<String> {
    let listing = c.git_out(&["-C", s(r), "worktree", "list", "--porcelain"]);
    let entry = listing.split("\n\n").find(|e| e.lines().next() == Some(&format!("worktree {}", wt.display()))).unwrap();
    entry.lines().find_map(|l| l.strip_prefix("locked")).map(|l| l.trim().to_string())
}

#[test]
fn unlock_agent_refuses_a_lock_that_does_not_name_that_agent_and_leaves_it() {
    // Another agent, one whose id only starts with the asked one, no agent at
    // all, and a lock with no reason.
    for reason in ["claude agent agent-ffff (pid 7)", "claude agent agent-a8cbf0 (pid 7)", "kept for a8cb", ""] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r2400b", "agent-a8cb");
        if reason.is_empty() {
            c.git_ok(&["-C", s(&r), "worktree", "lock", s(&wt)]);
        } else {
            lock_as(&c, &r, &wt, reason);
        }
        c.set_agents(&format!(r#"[{{"name":"skills-idle","pane_id":"w8:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
        c.clear_calls();
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{reason}: {}", run.text());
        assert!(run.stderr.contains("the lock does not name agent a8cb"), "{reason}: {}", run.text());
        assert_eq!(lock_of(&c, &r, &wt).as_deref(), Some(reason), "{}", run.text());
        assert!(!c.calls().contains("herdr pane close"), "{reason}: {}", c.calls());
    }
}

#[test]
fn without_unlock_agent_an_agents_locked_worktree_is_refused_and_stays_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400c", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 7)");
    for flags in [&[][..], &["--discard"]] {
        let args: Vec<&str> = ["--repo", s(&r), "caneff/merged-one"].iter().chain(flags).copied().collect();
        let run = c.mc(Tools::NoHerdr, &args, &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
        assert_eq!(lock_of(&c, &r, &wt).as_deref(), Some("claude agent agent-a8cb (pid 7)"), "{}", run.text());
    }
}

#[test]
fn unlock_agent_leaves_the_lock_when_another_guard_refuses_or_the_run_is_dry() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400d", "agent-a8cb");
    lock_as(&c, &r, &wt, "claude agent agent-a8cb (pid 7)");
    let args = ["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"];
    std::fs::write(wt.join("notes"), "unsaved").unwrap();
    let run = c.mc(Tools::NoHerdr, &args, &[]);
    assert!(!run.ok && run.stderr.contains("untracked"), "{}", run.text());
    assert!(lock_of(&c, &r, &wt).is_some(), "{}", run.text());

    std::fs::remove_file(wt.join("notes")).unwrap();
    let dry = c.mc(Tools::NoHerdr, &[&args[..], &["--dry-run"]].concat(), &[]);
    assert!(dry.ok && wt.is_dir() && lock_of(&c, &r, &wt).is_some(), "{}", dry.text());
    assert!(dry.stdout.contains("would unlocking the worktree at"), "{}", dry.text());
}

#[test]
fn unlock_agent_cleans_up_a_worktree_that_is_not_locked() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r2400e", "agent-a8cb");
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--unlock-agent", "a8cb"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn unlock_agent_wants_an_id_and_the_single_branch_form() {
    let c = Cleanup::new();
    let r = c.mkfixture("r2400f");
    for (args, want) in [
        (&["caneff/merged-one", "--unlock-agent"][..], "--unlock-agent needs an agent id"),
        (&["caneff/merged-one", "--unlock-agent", "--dry-run"], "--unlock-agent needs an agent id"),
        (&["--sweep", "--unlock-agent", "a8cb"], "--unlock-agent takes one branch, not --sweep"),
        (&["--reap", "--unlock-agent", "a8cb"], "--unlock-agent takes one branch, not --reap"),
    ] {
        let args: Vec<&str> = ["--repo", s(&r)].iter().chain(args).copied().collect();
        let run = c.mc(Tools::NoHerdr, &args, &[]);
        assert!(!run.ok && run.stderr.contains(want), "{args:?}: {}", run.text());
    }
    assert!(c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn help_documents_unlock_agent() {
    let c = Cleanup::new();
    let run = c.mc(Tools::NoHerdr, &["--help"], &[]);
    assert!(run.ok && run.stdout.contains("[--unlock-agent <id>]") && run.stdout.contains("claude agent agent-<id>"), "{}", run.text());
}

#[test]
fn a_failure_after_the_removal_still_closes_the_herdr_workspace() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r9", "implement-4");
    std::fs::write(r.join(".git/refs/heads/caneff/merged-one.lock"), "").unwrap();
    c.set_workspaces_at(&[("w6", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && !wt.exists(), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr workspace close w6"), "{}", c.calls());
}

#[test]
fn the_worktree_under_cleanup_is_not_a_stale_sibling() {
    let c = Cleanup::new();
    let r = c.mkfixture("r8");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &[s(&wts.join("implement-3")), "caneff/ff-merged"]);
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(run.stale(), vec![wts.join("agent-old").display().to_string()], "{}", run.text());
}

fn blocker_lines(run: &support::cleanup::Run) -> Vec<String> {
    run.stdout.lines().filter(|l| l.starts_with("blocker: ") || l.starts_with("blockers: ")).map(str::to_string).collect()
}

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

#[test]
fn an_idle_herdr_agents_pane_is_closed_and_the_cleanup_proceeds() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r10", "implement-5");
    c.set_agents(&format!(r#"[{{"name":"skills-idle","pane_id":"w7:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    c.set_workspaces_at(&[("w10", &wt)]);
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let calls = c.calls();
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(calls.lines().any(|l| l == "herdr pane close w7:p1"), "{calls}");
    assert!(calls.lines().any(|l| l == "herdr workspace close w10"), "{calls}");
    assert!(run.has("closing idle herdr agent skills-idle's pane (w7:p1)"), "{}", run.text());
}

#[test]
fn a_done_herdr_agent_counts_as_idle() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r10", "implement-5");
    c.set_agents(&format!(r#"[{{"name":"skills-done","pane_id":"w7:p2","cwd":"{}/sub","agent_status":"done"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr pane close w7:p2"), "{}", c.calls());
}

#[test]
fn a_working_or_blocked_herdr_agent_refuses() {
    for status in ["working", "blocked"] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r10", "implement-5");
        c.set_agents(&format!(r#"[{{"name":"skills-{status}","pane_id":"w8:p1","cwd":"{}","agent_status":"{status}"}}]"#, wt.display()));
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{status}: {}", run.text());
        assert!(run.stderr.contains(&format!("herdr agent skills-{status} (w8:p1)")), "{}", run.text());
    }
}

#[test]
fn a_working_sibling_refuses_before_an_idle_agents_pane_is_closed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r12", "implement-7");
    c.set_agents(&format!(
        r#"[{{"name":"skills-idle2","pane_id":"w9:p1","cwd":"{w}","agent_status":"idle"}},{{"name":"skills-working2","pane_id":"w9:p2","cwd":"{w}","agent_status":"working"}}]"#,
        w = wt.display()
    ));
    c.clear_calls();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(!c.calls().contains("herdr pane close"), "{}", c.calls());
}

#[test]
fn a_failed_herdr_pane_close_refuses_explicitly() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r13", "implement-8");
    c.set_agents(&format!(r#"[{{"name":"skills-stuck","pane_id":"w11:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("HERDR_PANE_CLOSE_FAIL", "w11:p1")]);
    let want = format!("merge-cleanup: refusing to remove {} — failed to close herdr agent skills-stuck's pane (w11:p1)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"));
}

#[test]
fn a_live_registry_pid_with_no_herdr_agent_still_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r11", "implement-6");
    c.session("r11", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.has(&format!("pid {}", me())) && wt.is_dir(), "{}", run.text());
}

/// A registry record whose pid is alive but whose `procStart` doesn't match
/// that pid's own `/proc/<pid>/stat` starttime is a stale record from a dead
/// session whose pid has since been reused, not a live one — the live-session
/// guard must not refuse the removal over it.
#[test]
fn a_registry_pid_alive_but_reused_does_not_block_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r17", "implement-851");
    c.session("r17", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"not-the-real-start"}}"#, me(), wt.display()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_herdr_agent_with_no_name_refuses_whatever_its_status() {
    // An agent herdr cannot name cannot be classified, so it blocks — alone
    // and idle, or working behind a registry session it would explain.
    for (status, registry) in [("idle", false), ("working", true)] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r22", "implement-22");
        if registry {
            c.session("r22", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-22"}}"#, me(), wt.display()));
        }
        c.set_agents(&format!(
            r#"[{{"pane_id":"w22:p1","cwd":"{}","agent_status":"{status}","agent_session":{{"value":"sess-22"}}}}]"#,
            wt.display()
        ));
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        assert!(!run.ok && run.stderr.contains("a live session is in it: an unnamed herdr agent (w22:p1)"), "{status}: {}", run.text());
        assert!(wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{status}");
        assert!(!c.calls().contains("pane close"), "{}", c.calls());
    }
}

/// Runs merge-cleanup on the merged branch with the debug-build failpoint
/// `MERGE_CLEANUP_AFTER_GUARDS` set to `sh -c` text run once both guards
/// have passed and before the removal.
fn mc_with_late(c: &Cleanup, r: &std::path::Path, extra: &[&str], late: &str) -> support::cleanup::Run {
    let mut args = vec!["--repo", s(r), "caneff/merged-one"];
    args.extend_from_slice(extra);
    c.mc(Tools::NoHerdr, &args, &[("MERGE_CLEANUP_AFTER_GUARDS", late)])
}

#[test]
fn a_file_that_appears_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r30", "implement-879a");
    let late = wt.join("late-note");
    let run = mc_with_late(&c, &r, &[], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file() && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — 1 untracked file(s) would be lost: late-note (appeared after the guards passed)",
        wt.display()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn discard_covers_only_what_the_guards_reported_not_a_file_that_appears_after() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r31", "implement-879b");
    std::fs::write(wt.join("reported"), "seen by the guard\n").unwrap();
    let late = wt.join("late-note");
    let run = mc_with_late(&c, &r, &["--discard"], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file() && wt.join("reported").is_file(), "{}", run.text());
    assert!(run.stderr.contains("1 untracked file(s) would be lost: late-note (appeared after the guards passed)"), "{}", run.text());
}

#[test]
fn discard_does_not_cover_a_file_that_appears_inside_a_reported_untracked_directory() {
    // Git collapses an untracked directory to one `dir/` entry, so a file
    // added inside it after the guards read the same as before.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r33", "implement-879d");
    std::fs::create_dir_all(wt.join("evidence")).unwrap();
    std::fs::write(wt.join("evidence/a.log"), "seen by the guard\n").unwrap();
    let late = wt.join("evidence/b.log");
    let run = mc_with_late(&c, &r, &["--discard"], &format!("echo unsaved > '{}'", late.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(late.is_file(), "{}", run.text());
    assert!(run.stderr.contains("1 untracked file(s) would be lost: evidence/b.log (appeared after the guards passed)"), "{}", run.text());
}

#[test]
fn a_session_whose_idle_pane_the_guard_closed_does_not_refuse_the_recheck() {
    // Once its pane is closed herdr stops listing the agent, but the
    // session's pid can outlive that; the guard already cleared it.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r34", "implement-879e");
    c.session("r34", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-34","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-34","pane_id":"w34:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-34"}}}}]"#,
        wt.display()
    ));
    let agents = c.root().join("agents.json");
    let late = format!(r#"echo '{{"result":{{"agents":[]}}}}' > '{}'"#, agents.display());
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(std::fs::read_to_string(&agents).unwrap().contains(r#""agents":[]"#), "the failpoint did not run");
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn an_idle_herdr_agent_that_appears_after_the_guards_refuses_the_removal() {
    // An idle agent explains its own registry session and is no blocker to
    // `live_items`, so one that arrived after `guard_live` passed the recheck
    // with a pane nobody closed.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r35", "implement-879f");
    let staged_agents = c.root().join("staged-agents.json");
    std::fs::write(
        &staged_agents,
        format!(
            r#"{{"result":{{"agents":[{{"name":"skills-late","pane_id":"w35:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-35"}}}}]}}}}"#,
            wt.display()
        ),
    )
    .unwrap();
    let staged_session = c.root().join("staged-session.json");
    std::fs::write(&staged_session, format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-35","procStart":"{}"}}"#, me(), wt.display(), me_start())).unwrap();
    let session = c.home().join(".claude/sessions/late.json");
    let late = format!(
        "cat '{}' > '{}' && cat '{}' > '{}'",
        staged_agents.display(),
        c.root().join("agents.json").display(),
        staged_session.display(),
        session.display()
    );
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(session.is_file(), "the failpoint did not run: {}", run.text());
    assert!(!run.ok && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — a live session is in it: herdr agent skills-late (w35:p1) (appeared after the guards passed)",
        wt.display()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn a_live_session_that_appears_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r32", "implement-879c");
    let staged = c.root().join("staged-session.json");
    std::fs::write(&staged, format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start())).unwrap();
    let dest = c.home().join(".claude/sessions/late.json");
    let run = mc_with_late(&c, &r, &[], &format!("cat '{}' > '{}'", staged.display(), dest.display()));
    assert!(!run.ok, "{}", run.text());
    assert!(dest.is_file() && wt.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    let want = format!(
        "merge-cleanup: refusing to remove {} — a live session is in it: pid {} (appeared after the guards passed)",
        wt.display(),
        me()
    );
    assert!(run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn a_registry_session_matching_an_idle_herdr_agent_has_its_pane_closed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r14", "implement-745a");
    c.session("r14", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-14"}}"#, me(), wt.display()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-14","pane_id":"w12:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-14"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(c.calls().lines().any(|l| l == "herdr pane close w12:p1"), "{}", c.calls());
}

#[test]
fn a_registry_session_matching_a_working_herdr_agent_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r15", "implement-745b");
    c.session("r15", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-15"}}"#, me(), wt.display()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-15","pane_id":"w13:p1","cwd":"{}","agent_status":"working","agent_session":{{"value":"sess-15"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("herdr agent skills-15 (w13:p1)") && wt.is_dir(), "{}", run.text());
}

#[test]
fn a_registry_session_with_no_matching_herdr_agent_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r16", "implement-745c");
    c.session("r16", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-16-unmatched","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    c.set_agents(&format!(
        r#"[{{"name":"skills-16","pane_id":"w14:p1","cwd":"{}","agent_status":"idle","agent_session":{{"value":"sess-other"}}}}]"#,
        wt.display()
    ));
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains(&format!("a live session is in it: pid {}", me())) && wt.is_dir(), "{}", run.text());
    assert!(!c.calls().contains("pane close"), "{}", c.calls());
}

/// The sweep root: `other` holds merged branches, a stale sibling and
/// implement-9's workspace (with a herdr workspace w4); `noremote` has a
/// branch nothing can prove merged.
fn sweep_root(c: &Cleanup) -> std::path::PathBuf {
    let root = c.root().join("src");
    let other = c.mkfixture("src/other");
    let nr = root.join("noremote");
    std::fs::create_dir_all(&nr).unwrap();
    c.git_ok(&["init", "-q", "-b", "main", s(&nr)]);
    support::identity::fixture_identity_via(&support::cleanup::output, &nr, c.tmp.path());
    std::fs::write(nr.join("f"), "x\n").unwrap();
    c.git_ok(&["-C", s(&nr), "add", "f"]);
    c.git_ok(&["-C", s(&nr), "commit", "-qm", "x"]);
    c.git_ok(&["-C", s(&nr), "branch", "caneff/untracked"]);
    let wts = other.join(".claude/worktrees");
    c.worktree_add(&other, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    c.worktree_add(&other, &[s(&wts.join("implement-9")), "caneff/merged-one"]);
    c.set_workspaces_at(&[("w4", &wts.join("implement-9"))]);
    root
}

#[test]
fn a_dry_run_sweep_labels_its_plan_never_asks_and_deletes_nothing() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    assert!(run.ok && run.stdout.lines().any(|l| l.starts_with("sweep plan (dry run): ")), "{}", run.text());
    assert!(!run.has("[y/N]"), "{}", run.text());
    assert!(c.has_branch(&root.join("other"), "caneff/merged-one"));
}

#[test]
fn a_sweep_with_stdin_not_a_terminal_prints_the_plan_refuses_and_deletes_nothing() {
    // A closed or piped stdin is told apart from an answered no, and no
    // question is asked that nobody can answer.
    for piped in [None, Some("y\n")] {
        let c = Cleanup::new();
        let root = sweep_root(&c);
        let other = root.join("other");
        let args = ["--sweep", "--root", s(&root)];
        let run = match piped {
            None => c.mc(Tools::Full, &args, &[]),
            Some(input) => c.mc_piped(Tools::Full, &args, input),
        };
        assert!(!run.ok && run.stderr.contains("merge-cleanup: stdin is not a terminal; pass --yes"), "{}", run.text());
        assert!(!run.has("[y/N]") && !run.has("nothing deleted"), "{}", run.text());
        assert!(c.has_branch(&other, "caneff/merged-one") && other.join(".claude/worktrees/implement-9").is_dir(), "{}", run.text());
        assert!(run.has("  other caneff/merged-one  0 commits past PR #7"), "{}", run.text());
        assert!(run.has("merged branch(es) under") && !run.has("(dry run)"), "{}", run.text());
    }
}

#[test]
fn a_sweep_answered_n_at_the_terminal_deletes_nothing_reports_stale_and_exits_zero() {
    // A deliberate no is not a failure, and still shows the stale list.
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let run = c.mc_tty(Tools::Full, &["--sweep", "--root", s(&root)], "n\n");
    assert!(run.ok && run.terminal.contains("nothing deleted (answer y, or pass --yes)"), "{}", run.terminal);
    assert!(!run.terminal.contains("stdin is not a terminal"), "{}", run.terminal);
    let stale = format!("stale, not removed:\n  {}\n", other.join(".claude/worktrees/agent-old").display());
    assert!(run.stdout.contains(&stale), "{}", run.stdout);
    assert!(!run.stdout.contains("sweep summary") && !run.stdout.contains("== "), "{}", run.stdout);
    assert!(c.has_branch(&other, "caneff/merged-one") && other.join(".claude/worktrees/implement-9").is_dir());
    assert!(!c.calls().contains("close"), "{}", c.calls());
}

#[test]
fn a_sweep_with_yes_cleans_counts_and_reports() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&other, "caneff/merged-one"), "{}", run.text());

    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.contains(&"  other  caneff/merged-one  cleaned  0 commits past PR #7"), "{rows:#?}");
    assert!(rows.contains(&"  other  caneff/ff-merged   cleaned  0 commits past origin/main"), "{rows:#?}");

    let stale_at = run.line_of("stale, not removed").expect("no stale report");
    assert!(run.line_of("closing herdr workspace w4").unwrap() > stale_at, "{}", run.text());
    assert!(c.has_branch(&root.join("noremote"), "caneff/untracked") && !run.has("noremote caneff/untracked"), "{}", run.text());
    assert!(run.stale().contains(&other.join(".claude/worktrees/agent-old").display().to_string()), "{}", run.text());
    assert!(other.join(".claude/worktrees/agent-old").is_dir());
}

#[test]
fn a_sweep_piped_through_cat_still_shows_the_question_and_y_cleans() {
    // The question goes to the terminal, not into the pipe.
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let run = c.mc_tty(Tools::Full, &["--sweep", "--root", s(&root)], "y\n");
    let question = "delete these branches and their worktrees? [y/N] ";
    assert!(run.ok && run.terminal.contains(question), "terminal: {}\npipe: {}", run.terminal, run.stdout);
    assert!(!run.stdout.contains("[y/N]") && run.stdout.contains("sweep summary"), "{}", run.stdout);
    assert!(!c.has_branch(&root.join("other"), "caneff/merged-one"));
}

#[test]
fn a_sweep_with_nothing_merged_says_so() {
    let c = Cleanup::new();
    let root = c.root().join("empty-src");
    std::fs::create_dir_all(&root).unwrap();
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root)], &[]);
    assert!(run.ok && run.has(&format!("sweep summary\n  nothing merged to clean up under {}", root.display())), "{}", run.text());
}

fn lane_env(c: &Cleanup) -> (String, String) {
    let log = c.root().join("lane-install.log");
    let bin = c.root().join("installed-bin");
    std::fs::write(&log, "").unwrap();
    std::fs::write(&bin, "OLD\n").unwrap();
    (log.display().to_string(), bin.display().to_string())
}

#[test]
fn rebuilds_after_a_pull_that_changed_the_crate() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r17", true);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    // `flow/lane-install.sh` records the sha it built from on every
    // successful install, so a later run with no pull of its own can still
    // tell whether the binaries are current.
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    assert_eq!(std::fs::read_to_string(&build_sha_file).unwrap().trim(), c.rev(&r, "main"));
}

/// A missing record is untrusted, not a green light — it rebuilds even when
/// the pull that just ran did not touch flow/lane, the same as when it did.
/// `flow/lane-install.sh` always writes the record on success, so this is the
/// recovery path for whatever ran before that existed (a plain install, a
/// lost or corrupted file).
#[test]
fn no_recorded_build_sha_rebuilds_even_when_the_pull_did_not_touch_the_crate() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r18", false);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"));
}

/// The exact failure shape: no record at all (a plain lane-install ran before
/// it existed), and main is already at the tip when this run starts, so this
/// run's own `git pull --ff-only` moves nothing. The old old_head/new_head
/// check read that as "nothing to do"; a missing record must rebuild anyway.
#[test]
fn no_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r23", true);
    // Simulate main already advanced by another process before this run
    // starts, so this run's own `git pull --ff-only` is a no-op.
    c.git_ok(&["-C", r.to_str().unwrap(), "merge", "-q", "--ff-only", "origin/main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
}

#[test]
fn a_failed_rebuild_reports_the_error_keeps_the_old_binary_and_does_not_fail() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r19", true);
    let env = [("LANE_INSTALL_LOG", log.as_str()), ("LANE_INSTALLED_BIN", bin.as_str()), ("LANE_INSTALL_FAIL", "1")];
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &env);
    assert!(run.ok, "{}", run.text());
    assert!(run.stderr.contains("merge-cleanup: lane rebuild failed, keeping the installed binaries:\ncompile error: boom"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "OLD\n");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"));
}

#[test]
fn a_dry_run_never_rebuilds() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r20", true);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial", "--dry-run"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && !run.has("rebuilding"), "{}", run.text());
    // The dry-run guard sits after the fast-forward's own `step` call, so a
    // dry run still says what it would have pulled.
    assert!(run.has("would fast-forwarding main in"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "");
}

/// A recorded build sha older than the tip rebuilds even when this run's own
/// pull is a no-op (main already at the tip when this run starts).
#[test]
fn a_stale_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r21", true);
    let stale = c.rev(&r, "main");
    // Simulate main already advanced by another process before this run
    // starts, so this run's own `git pull --ff-only` is a no-op.
    c.git_ok(&["-C", r.to_str().unwrap(), "merge", "-q", "--ff-only", "origin/main"]);
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    std::fs::create_dir_all(build_sha_file.parent().unwrap()).unwrap();
    std::fs::write(&build_sha_file, format!("{stale}\n")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("flow/lane changed: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    assert_eq!(std::fs::read_to_string(&build_sha_file).unwrap().trim(), c.rev(&r, "main"));
}

/// The mirror case — even when *this run's own* pull moves HEAD onto a commit
/// touching flow/lane (which the old old_head-vs-new_head check alone would
/// read as "rebuild"), a build sha already recorded at that same tip says the
/// binaries are already current and must still skip.
#[test]
fn a_recorded_build_sha_already_at_the_tip_skips_even_when_this_runs_pull_moves_head() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r22", true);
    let tip = c.rev(&r, "origin/main");
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    std::fs::create_dir_all(build_sha_file.parent().unwrap()).unwrap();
    std::fs::write(&build_sha_file, format!("{tip}\n")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && !run.has("rebuilding"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "OLD\n");
    assert_eq!(c.rev(&r, "main"), tip);
}

fn dirty(wt: &std::path::Path, kind: &str) {
    match kind {
        "modified" => std::fs::write(wt.join("f"), "changed\n").unwrap(),
        "untracked" => std::fs::write(wt.join("notes"), "unsaved\n").unwrap(),
        other => panic!("no such kind of dirty file: {other}"),
    }
}

#[test]
fn a_worktree_with_a_modified_or_untracked_file_is_refused_naming_it() {
    // An idle herdr agent sits in the worktree: the refusal comes before the
    // live-session guard would close its pane. `status.showUntrackedFiles=no`
    // hides untracked files from a bare `git status`, but not from the guard.
    for (kind, name, hide_untracked) in [("modified", "f", false), ("untracked", "notes", false), ("untracked", "notes", true)] {
        let c = Cleanup::new();
        let (r, wt) = lane_workspace(&c, "r23", "implement-23");
        if hide_untracked {
            c.git_ok(&["-C", s(&r), "config", "status.showUntrackedFiles", "no"]);
        }
        dirty(&wt, kind);
        c.set_agents(&format!(r#"[{{"name":"skills-23","pane_id":"w23:p1","cwd":"{}","agent_status":"idle"}}]"#, wt.display()));
        c.clear_calls();
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
        let want = format!("merge-cleanup: refusing to remove {} — 1 {kind} file(s) would be lost: {name} (--discard overrides)", wt.display());
        assert!(!run.ok && run.stderr.contains(&want), "{kind} {hide_untracked}: {}", run.text());
        assert!(wt.join(name).is_file() && c.has_branch(&r, "caneff/merged-one"), "{kind}: {}", run.text());
        assert!(!c.calls().contains("pane close"), "{kind}: {}", c.calls());
    }
}

#[test]
fn a_worktree_git_cannot_read_is_never_removed() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let wt = other.join(".claude/worktrees/implement-9");
    // A corrupt index: `git status` fails, `git worktree remove --force` would not.
    std::fs::write(other.join(".git/worktrees/implement-9/index"), "junk\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&other), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — git status failed there", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(run.has("  other caneff/merged-one  0 commits past PR #7  worktree: git status failed (unreadable, not removed)"), "{}", run.text());
    assert!(run.has("  other  caneff/merged-one  unreadable, not removed  0 commits past PR #7"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&other, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn force_alone_still_refuses_a_dirty_worktree_and_discard_removes_it() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r24", "implement-24");
    dirty(&wt, "modified");
    dirty(&wt, "untracked");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains("1 modified, 1 untracked file(s) would be lost: f, notes"), "{}", run.text());
    assert!(wt.join("notes").is_file() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("--discard: {} — 1 modified, 1 untracked file(s) would be lost: f, notes", wt.display())), "{}", run.text());
}

/// A workspace on `caneff/open-one`, which no PR landed: `--force` skips the
/// merged check, so a removal there has no landing to discard scratch under.
fn unlanded_workspace(c: &Cleanup, rel: &str, name: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let wt = r.join(".claude/worktrees").join(name);
    c.worktree_add(&r, &[s(&wt), "caneff/open-one"]);
    (r, wt)
}

fn ignored_dirs(r: &std::path::Path, wt: &std::path::Path, names: &[&str]) {
    let exclude: String = names.iter().map(|n| format!("{n}/\n")).collect();
    std::fs::write(r.join(".git/info/exclude"), exclude).unwrap();
    for n in names {
        std::fs::create_dir_all(wt.join(n)).unwrap();
        std::fs::write(wt.join(n).join("x"), "x\n").unwrap();
    }
}

#[test]
fn an_unlanded_worktree_holding_scratch_is_refused_naming_it() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r26", "implement-26");
    ignored_dirs(&r, &wt, &[".scratch", "node_modules"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: .scratch/x (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && c.has_branch(&r, "caneff/open-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force", "--dry-run"], &[]);
    assert!(!run.ok && run.stderr.contains(&want) && !run.has("would remove"), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && c.has_branch(&r, "caneff/open-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force", "--discard"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/open-one"), "{}", run.text());
    assert!(run.has(&format!("--discard: {} — 1 ignored file(s) would be lost: .scratch/x", wt.display())), "{}", run.text());
}

#[test]
fn a_landed_branchs_scratch_is_discarded_without_discard_and_each_file_listed() {
    // #1699: scratch is evidence only until the branch lands; after that
    // everything worth keeping is in the review cache.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r26c", "implement-26");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch/sub")).unwrap();
    std::fs::write(wt.join(".scratch/a.log"), "x\n").unwrap();
    std::fs::write(wt.join(".scratch/sub/b.log"), "x\n").unwrap();

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && wt.join(".scratch/a.log").is_file(), "{}", run.text());
    assert!(run.has(&format!("would discard 2 scratch file(s) in {}:", wt.display())), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
    assert!(run.has(&format!("discarded 2 scratch file(s) in {}:", wt.display())), "{}", run.text());
    assert!(run.has("  .scratch/a.log") && run.has("  .scratch/sub/b.log"), "{}", run.text());
    assert!(!run.stderr.contains("refusing"), "{}", run.text());
}

#[test]
fn an_unlanded_branchs_scratch_still_blocks_and_force_does_not_discard_it() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r26d", "implement-27");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/a.log"), "x\n").unwrap();

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--dry-run"], &[]);
    assert!(blocker_lines(&run).contains(&"blocker: scratch 1 file(s): .scratch/a.log".to_string()), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains("1 ignored file(s) would be lost: .scratch/a.log"), "{}", run.text());
    assert!(wt.join(".scratch/a.log").is_file(), "{}", run.text());
}

#[test]
fn a_landed_branch_with_scratch_and_another_ignored_file_still_refuses_without_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r26e", "implement-26");
    ignored_dirs(&r, &wt, &[".scratch", "build"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: build/x", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && wt.join("build/x").is_file(), "{}", run.text());
}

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
fn six_or_more_ignored_names_are_all_shown_none_elided() {
    // Ignored names must not share the NAMES_SHOWN-capped list: six or more
    // non-cache ignored entries would push one into
    // "and N more". Non-cache ignored is exactly what --discard destroys
    // unseen, so none of it may be capped; only modified/untracked names are.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r33", "implement-33");
    ignored_dirs(&r, &wt, &["z1", "z2", "z3", "z4", "z5", "z6"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!(
        "merge-cleanup: refusing to remove {} — 6 ignored file(s) would be lost: z1/x, z2/x, z3/x, z4/x, z5/x, z6/x (--discard overrides)",
        wt.display()
    );
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn an_empty_ignored_directory_is_removed_and_named() {
    // `--ignored=matching` collapses an ignored directory to one entry
    // whatever it holds, so an empty one would read as "1 ignored file(s)"
    // and force a needless --discard. Nothing is lost, so it does not refuse;
    // the run still names what it took, so the output stays a full account of
    // what cleanup touched.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r32", "implement-32");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    std::fs::create_dir(wt.join(".scratch")).unwrap();
    let at = wt.join(".scratch");

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert!(run.ok && run.has(&format!("would remove the empty ignored directory at {}", at.display())), "{}", run.text());
    assert!(at.is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && run.has(&format!("removing the empty ignored directory at {}", at.display())), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn an_ignored_directory_of_only_empty_subdirectories_is_empty_too() {
    // "Zero files" means nowhere beneath it, not just at the top: a walk that
    // stopped at the first directory entry would call this one work.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r34", "implement-34");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\n").unwrap();
    std::fs::create_dir_all(wt.join("e2e-artifacts/shots/full")).unwrap();
    let at = wt.join("e2e-artifacts");

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && run.has(&format!("removing the empty ignored directory at {}", at.display())), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_full_ignored_directory_refuses_with_its_real_count_and_names() {
    // The dangerous direction: one collapsed entry read as "1 ignored file(s)
    // would be lost" however much it held, so --discard would be approved
    // against a count that understated the loss. The refusal states every
    // file, at any depth.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r35", "implement-35");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\n").unwrap();
    std::fs::create_dir_all(wt.join("e2e-artifacts/shots")).unwrap();
    for f in ["e2e-artifacts/a.png", "e2e-artifacts/c.png", "e2e-artifacts/shots/b.png"] {
        std::fs::write(wt.join(f), "x\n").unwrap();
    }
    let want = format!(
        "merge-cleanup: refusing to remove {} — 3 ignored file(s) would be lost: e2e-artifacts/a.png, e2e-artifacts/c.png, e2e-artifacts/shots/b.png (--discard overrides)",
        wt.display()
    );
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn an_unreadable_ignored_directory_still_refuses() {
    // Fail closed: a walk that cannot read the directory says nothing about
    // what is in it, and an io::Error read as "nothing in there" would
    // approve a destructive removal on a permission error.
    use std::os::unix::fs::PermissionsExt;
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r36", "implement-36");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\n").unwrap();
    let at = wt.join("e2e-artifacts");
    std::fs::create_dir(&at).unwrap();
    std::fs::write(at.join("shot.png"), "x\n").unwrap();
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o000)).unwrap();
    if std::fs::read_dir(&at).is_ok() {
        // Root, or a filesystem that ignores modes: the directory is still
        // readable, so this run would witness nothing. Say so rather than
        // fail, and leave the tree as found.
        std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
        eprintln!("skipped: chmod 000 did not make the directory unreadable here");
        return;
    }

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: e2e-artifacts/ (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(at.join("shot.png").is_file() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_quoted_ignored_directory_is_classified_by_its_contents_too() {
    // git quotes a porcelain path holding a non-ASCII byte
    // (`core.quotePath`), and the quoted form ends with `"`, not `/`.
    // Matching on the slash would file `café/` as a plain file and never walk
    // it, so for such a name an empty one still forces a --discard, and a
    // full one still claims "1 ignored file(s)" whatever it held.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r37", "implement-37");
    std::fs::write(r.join(".git/info/exclude"), "café/\n").unwrap();
    std::fs::create_dir(wt.join("café")).unwrap();
    for f in ["a.png", "b.png"] {
        std::fs::write(wt.join("café").join(f), "x\n").unwrap();
    }
    let want = format!(
        "merge-cleanup: refusing to remove {} — 2 ignored file(s) would be lost: café/a.png, café/b.png (--discard overrides)",
        wt.display()
    );
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());

    // The same name, emptied: nothing to lose, so it is removed and named.
    for f in ["a.png", "b.png"] {
        std::fs::remove_file(wt.join("café").join(f)).unwrap();
    }
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && run.has(&format!("removing the empty ignored directory at {}", wt.join("café").display())), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn the_empty_directory_line_is_not_printed_when_nothing_is_removed() {
    // The line must not be printed inside guard_files, which runs before the
    // live-session guard: a worktree someone was still working in would
    // announce a removal that never happened — the inverse of the full
    // account of what cleanup touched that the line exists for.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r38", "implement-38");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\n").unwrap();
    std::fs::create_dir(wt.join("e2e-artifacts")).unwrap();
    c.session("live", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("a live session is in it"), "{}", run.text());
    assert!(!run.stdout.contains("the empty ignored directory"), "{}", run.text());
    assert!(wt.join("e2e-artifacts").is_dir() && c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_quoted_rename_decodes_both_of_its_paths() {
    // Porcelain v1 writes a rename as `<orig> -> <new>` with each path quoted
    // on its own, so decoding the line as one path strips the outer quotes
    // and leaves the inner pair stranded — `"a" -> "b"` would read as `a" ->
    // "b`. Only the displayed name is affected, never a refusal, but a guard
    // that exists to say what is about to be destroyed has to name it
    // correctly.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r39", "implement-39");
    std::fs::write(wt.join("café.txt"), "x\n").unwrap();
    c.git_ok(&["-C", s(&wt), "add", "café.txt"]);
    c.git_ok(&["-C", s(&wt), "commit", "-qm", "add it"]);
    c.git_ok(&["-C", s(&wt), "mv", "café.txt", "naïve.txt"]);

    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", "--force"], &[]);
    let want = format!(
        "merge-cleanup: refusing to remove {} — 1 modified file(s) would be lost: café.txt -> naïve.txt (--discard overrides)",
        wt.display()
    );
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
}

#[test]
fn a_sibling_holding_only_caches_is_not_listed_stale() {
    let c = Cleanup::new();
    let r = c.mkfixture("r29");
    let wts = r.join(".claude/worktrees");
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-cached")), "origin/main"]);
    c.worktree_add(&r, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    ignored_dirs(&r, &wts.join("agent-cached"), &["target"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged", "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(run.stale(), vec![wts.join("agent-old").display().to_string()], "{}", run.text());
}

#[test]
fn a_sweep_with_yes_removes_a_landed_worktree_holding_only_scratch_and_caches() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let wt = other.join(".claude/worktrees/implement-9");
    ignored_dirs(&other, &wt, &[".scratch", "node_modules"]);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    let row = "  other caneff/merged-one  0 commits past PR #7  worktree: 0 modified, 0 untracked, 0 ignored, 1 cache";
    assert!(run.ok && run.stdout.lines().any(|l| l == row), "{}", run.text());
    assert!(run.has("discarded 1 scratch file(s)") && run.has("  .scratch/x"), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&other, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn a_sweep_never_removes_a_dirty_worktree_and_cleans_the_clean_ones() {
    // The dirty worktree holds caneff/ff-merged, which sorts before the clean
    // caneff/merged-one: the sweep goes on past a held row.
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let other = root.join("other");
    let wt = other.join(".claude/worktrees/implement-ff");
    c.worktree_add(&other, &[s(&wt), "caneff/ff-merged"]);
    dirty(&wt, "untracked");
    let held = "  other caneff/ff-merged  0 commits past origin/main  worktree: 0 modified, 1 untracked, 0 ignored, 0 cache (dirty, not removed)";
    let clean = "  other caneff/merged-one  0 commits past PR #7  worktree: 0 modified, 0 untracked, 0 ignored, 0 cache";
    for flag in ["--dry-run", "--yes"] {
        let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), flag, "--discard"], &[]);
        assert!(!run.ok && run.stderr.contains("merge-cleanup: --discard takes one branch, not --sweep"), "{}", run.text());
    }
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    assert!(run.ok && run.stdout.lines().any(|l| l == held) && run.stdout.lines().any(|l| l == clean), "{}", run.stdout);

    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(run.ok && run.stdout.lines().any(|l| l == held), "{}", run.text());
    let rows: Vec<&str> = run.stdout.lines().skip_while(|l| *l != "sweep summary").skip(1).take_while(|l| l.starts_with("  ")).collect();
    assert!(rows.contains(&"  other  caneff/ff-merged   dirty, not removed  0 commits past origin/main"), "{rows:#?}");
    assert!(rows.contains(&"  other  caneff/merged-one  cleaned             0 commits past PR #7"), "{rows:#?}");
    assert!(wt.join("notes").is_file() && c.has_branch(&other, "caneff/ff-merged"), "{}", run.text());
    assert!(!c.has_branch(&other, "caneff/merged-one") && !other.join(".claude/worktrees/implement-9").exists(), "{}", run.text());
}

#[test]
fn a_repo_with_no_worktrees_dir_adds_no_stale_line() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    assert!(!root.join("noremote/.claude").exists());
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!run.has("*"), "{}", run.text());
    assert_eq!(run.stale(), vec![root.join("other/.claude/worktrees/agent-old").display().to_string()], "{}", run.text());

    let r = c.mkfixture("plain");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !run.has("stale, not removed"), "{}", run.text());
}

#[test]
fn a_sibling_whose_only_live_signal_is_an_idle_workers_own_session_is_stale() {
    for (status, stale) in [("idle", true), ("working", false)] {
        let c = Cleanup::new();
        let r = c.mkfixture("r21");
        let wts = r.join(".claude/worktrees");
        let sibling = wts.join("implement-done");
        c.worktree_add(&r, &["--detach", s(&sibling), "origin/main"]);
        c.session("worker", &format!(r#"{{"pid":{},"cwd":"{}","sessionId":"sess-21"}}"#, me(), sibling.display()));
        c.set_agents(&format!(
            r#"[{{"name":"skills-21","pane_id":"w21:p1","cwd":"{}","agent_status":"{status}","agent_session":{{"value":"sess-21"}}}}]"#,
            sibling.display()
        ));
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/ff-merged", "--dry-run"], &[]);
        assert!(run.ok, "{}", run.text());
        let want: Vec<String> = if stale { vec![sibling.display().to_string()] } else { vec![] };
        assert_eq!(run.stale(), want, "{status}: {}", run.text());
        assert!(sibling.is_dir() && !c.calls().contains("pane close"), "{}", c.calls());
    }
}

#[test]
fn a_reader_that_closes_early_gets_a_clean_nonzero_exit_no_panic_text() {
    let c = Cleanup::new();
    let root = sweep_root(&c);
    let (code, stderr) = c.mc_broken_pipe(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"]);
    assert_eq!(code, Some(lane::io_safe::BROKEN_PIPE_EXIT), "stderr: {stderr}");
    assert!(!stderr.contains("panicked"), "{stderr}");
    assert!(!stderr.contains("Broken pipe"), "{stderr}");
}

/// A repo whose `.claude/worktrees/implement-<n>` workspaces hold merged
/// `implement-<n>` branches — what the reaper is pointed at.
fn reap_repo(c: &Cleanup, rel: &str, ns: &[&str]) -> std::path::PathBuf {
    let r = c.mkfixture(rel);
    for n in ns {
        c.mk_implement_branch(&r, n);
        let b = format!("implement-{n}");
        c.worktree_add(&r, &[s(&r.join(".claude/worktrees").join(&b)), &b]);
    }
    r
}

#[test]
fn reap_without_yes_lists_each_workspace_and_removes_nothing() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r30", &["101"]);
    let wt = r.join(".claude/worktrees/implement-101");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r)], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has(&format!("  {}  would reap", wt.display())), "{}", run.text());
    assert!(run.has("reap summary: 1 would be reaped, 0 skipped (dry run; --yes removes)"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-101"), "{}", run.text());
}

#[test]
fn reap_with_yes_removes_the_landed_workspace_and_leaves_the_rest() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r31", &["101", "102"]);
    let (landed, kept) = (r.join(".claude/worktrees/implement-101"), r.join(".claude/worktrees/implement-102"));
    // implement-102 kept going past the sha its merged PR covers.
    std::fs::write(kept.join("f"), "one\nmore\n").unwrap();
    c.git_ok(&["-C", s(&kept), "commit", "-qam", "past the PR"]);
    let tip = c.rev(&r, "implement-101");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!landed.exists() && !c.has_branch(&r, "implement-101"), "{}", run.text());
    assert_eq!(c.git_out(&["-C", s(&r), "ls-remote", "--heads", "origin", "implement-101"]), "", "{}", run.text());
    assert_eq!(c.rev(&r, &format!("refs/deleted/implement-101@{short}")), tip);
    assert!(kept.is_dir() && c.has_branch(&r, "implement-102"), "{}", run.text());
    assert!(run.has(&format!("  {}  reaped", landed.display())), "{}", run.text());
    assert!(run.has(&format!("  {}  not merged, not removed", kept.display())), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn reap_skips_a_workspace_holding_work_and_names_the_files() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r32", &["103"]);
    let wt = r.join(".claude/worktrees/implement-103");
    std::fs::write(wt.join("notes"), "unsaved\n").unwrap();
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    let want = format!("  {}  dirty, not removed: 1 untracked file(s) would be lost: notes", wt.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-103"), "{}", run.text());
    assert!(run.has("reap summary: 0 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn reap_skips_a_workspace_with_a_live_session_and_names_it() {
    for who in ["registry", "herdr"] {
        let c = Cleanup::new();
        let r = reap_repo(&c, "r33", &["104"]);
        let wt = r.join(".claude/worktrees/implement-104");
        let want = match who {
            "registry" => {
                c.session("live", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
                format!("live session, not removed: pid {}", me())
            }
            _ => {
                c.set_agents(&format!(
                    r#"[{{"name":"skills-33","pane_id":"w33:p1","cwd":"{}","agent_status":"working"}}]"#,
                    wt.display()
                ));
                "live session, not removed: herdr agent skills-33 (w33:p1)".to_string()
            }
        };
        let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
        assert!(run.ok, "{who}: {}", run.text());
        assert!(run.has(&format!("  {}  {want}", wt.display())), "{who}: {}", run.text());
        assert!(wt.is_dir() && c.has_branch(&r, "implement-104"), "{who}: {}", run.text());
        assert!(!c.calls().contains("pane close"), "{who}: {}", c.calls());
    }
}

#[test]
fn reap_considers_only_this_repos_implement_workspaces() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r34", &["105"]);
    let other = reap_repo(&c, "r35", &["109"]);
    let wts = r.join(".claude/worktrees");
    // Landed, clean and dead like implement-105, and every one of them out
    // of the reaper's reach: a branch that is not implement-*, a workspace
    // outside .claude/worktrees/, one under a directory that merely starts
    // with that path, and another repo's workspace.
    c.worktree_add(&r, &[s(&wts.join("agent-old")), "caneff/merged-one"]);
    for (n, at) in [("107", r.join("elsewhere/implement-107")), ("108", r.join(".claude/worktrees-evil/implement-108"))] {
        c.mk_implement_branch(&r, n);
        c.worktree_add(&r, &[s(&at), &format!("implement-{n}")]);
    }

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("reap plan: 1 implement-* workspace(s) under"), "{}", run.text());
    assert!(!c.has_branch(&r, "implement-105"), "{}", run.text());
    for at in [
        wts.join("agent-old"),
        r.join("elsewhere/implement-107"),
        r.join(".claude/worktrees-evil/implement-108"),
        other.join(".claude/worktrees/implement-109"),
    ] {
        assert!(at.is_dir(), "{} was removed:\n{}", at.display(), run.text());
        assert!(!run.has(&at.display().to_string()), "{} was listed:\n{}", at.display(), run.text());
    }
    assert!(c.has_branch(&r, "caneff/merged-one") && c.has_branch(&r, "implement-107"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-108") && c.has_branch(&other, "implement-109"), "{}", run.text());
}

#[test]
fn reap_refuses_every_flag_that_would_let_it_override_a_guard() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r36", &["110"]);
    let wt = r.join(".claude/worktrees/implement-110");
    let cases: &[(&[&str], &str)] = &[
        (&["--reap", "--repo", s(&r), "implement-110"], "merge-cleanup: --reap takes no branch or PR"),
        (&["--reap", "--repo", s(&r), "7"], "merge-cleanup: --reap takes no branch or PR"),
        (&["--reap", "--repo", s(&r), "--yes", "--discard"], "merge-cleanup: --discard takes one branch, not --reap"),
        (&["--reap", "--repo", s(&r), "--yes", "--force"], "merge-cleanup: --force takes one branch, not --reap"),
        (&["--reap", "--sweep"], "merge-cleanup: --reap and --sweep are different forms"),
        (&["--reap", "--repo", s(&r), "--root", "/x"], "merge-cleanup: --root takes --sweep, not --reap"),
    ];
    for (args, want) in cases {
        let run = c.mc(Tools::Full, args, &[]);
        assert!(!run.ok && run.stderr.trim_end() == *want, "{args:?}: {}", run.text());
        assert!(wt.is_dir() && c.has_branch(&r, "implement-110"), "{args:?}: {}", run.text());
    }
}

#[test]
fn reap_with_both_dry_run_and_yes_removes_nothing() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r37", &["111"]);
    let wt = r.join(".claude/worktrees/implement-111");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes", "--dry-run"], &[]);
    assert!(run.ok && run.has("reap plan (dry run):"), "{}", run.text());
    assert!(wt.is_dir() && c.has_branch(&r, "implement-111"), "{}", run.text());
}

#[test]
fn reap_on_a_repo_with_no_implement_workspaces_says_so() {
    let c = Cleanup::new();
    let r = c.mkfixture("r38");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r)], &[]);
    let want = format!("nothing to reap under {}", r.join(".claude/worktrees").display());
    assert!(run.ok && run.has(&want), "{}", run.text());
}

/// Every claim here is one a test above holds the behaviour to — the dry-run
/// default (`reap_without_yes_...`), what --yes then does
/// (`reap_with_yes_...`), the missing overrides
/// (`reap_refuses_every_flag_...`) and the reach
/// (`reap_considers_only_this_repos_...`).
#[test]
fn help_describes_reap_as_dry_run_by_default_and_unable_to_discard() {
    let c = Cleanup::new();
    let run = c.mc(Tools::Full, &["--help"], &[]);
    assert!(run.ok);
    assert!(run.stdout.contains("  merge-cleanup --reap [--repo <path>] [--yes] [--dry-run]\n"), "{}", run.stdout);
    assert!(run.stdout.contains("--reap cleans up one repo's own implement-* workspaces"), "{}", run.stdout);
    assert!(run.stdout.contains("dry run by default: it removes nothing without --yes"), "{}", run.stdout);
    assert!(run.stdout.contains("no --discard and no --force"), "{}", run.stdout);
    assert!(run.stdout.contains("this run's own directory is in is skipped"), "{}", run.stdout);
}

#[test]
fn reap_run_from_inside_a_workspace_never_deletes_the_ground_it_stands_on() {
    // With no --repo the repo is the cwd, and a run started inside a
    // workspace must not list itself, remove the directory it was standing
    // in, and then report nonsense about every workspace after it.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r39", &["112", "113"]);
    let (here, next) = (r.join(".claude/worktrees/implement-112"), r.join(".claude/worktrees/implement-113"));
    let tip = c.rev(&r, "implement-113");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);

    let run = c.mc_in(Tools::Full, &here, &["--reap", "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(here.is_dir() && c.has_branch(&r, "implement-112"), "{}", run.text());
    assert!(run.has(&format!("  {}  this run's own directory, not removed", here.display())), "{}", run.text());
    assert!(!next.exists() && !c.has_branch(&r, "implement-113"), "{}", run.text());
    assert_eq!(c.git_out(&["-C", s(&r), "ls-remote", "--heads", "origin", "implement-113"]), "", "{}", run.text());
    assert_eq!(c.rev(&r, &format!("refs/deleted/implement-113@{short}")), tip, "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_workspace_that_goes_dirty_between_the_plan_and_the_removal_is_refused_not_failed() {
    // Pass 2 re-runs the guards, and a guard that refuses there is an answer
    // — "skipped and named", exit 0 — not a failure of the run. A pre-push
    // hook fired by the first workspace's own cleanup drops a file in the
    // second one, which is the race in the small.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r40", &["114", "115"]);
    let (first, second) = (r.join(".claude/worktrees/implement-114"), r.join(".claude/worktrees/implement-115"));
    let hook = r.join(".git/hooks/pre-push");
    write_executable(&hook, &format!("#!/bin/sh\necho unsaved > {}/notes\n", second.display()));

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-114"), "{}", run.text());
    let want = format!("  {}  dirty, not removed: 1 untracked file(s) would be lost: notes (refused at removal)", second.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(second.is_dir() && c.has_branch(&r, "implement-115"), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn reap_pointed_at_a_workspace_still_cleans_up_every_workspace() {
    // --repo may name a linked worktree, which is itself a candidate. Every
    // git call anchors at the primary checkout, so removing that one does
    // not pull the ground out from under the workspaces after it.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r41", &["116", "117"]);
    let wts = r.join(".claude/worktrees");
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&wts.join("implement-116")), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    for n in ["116", "117"] {
        assert!(!wts.join(format!("implement-{n}")).exists(), "implement-{n}: {}", run.text());
        assert!(!c.has_branch(&r, &format!("implement-{n}")), "implement-{n}: {}", run.text());
        assert_eq!(c.git_out(&["-C", s(&r), "ls-remote", "--heads", "origin", &format!("implement-{n}")]), "", "{}", run.text());
    }
    assert_eq!(deleted_records(&c, &r).len(), 2, "{:?}", deleted_records(&c, &r));
    assert!(run.has("reap summary: 2 reaped, 0 skipped"), "{}", run.text());
}

#[test]
fn a_branch_that_moved_to_another_worktree_since_the_plan_is_refused() {
    // The plan names a workspace, but the cleanup re-resolves the branch for
    // itself. A branch moved in between — here by a pre-push hook the first
    // workspace's own cleanup fires — would put a worktree the plan never
    // listed, outside .claude/worktrees/ at that, in reach of the removal.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r42", &["118", "119"]);
    let (first, planned) = (r.join(".claude/worktrees/implement-118"), r.join(".claude/worktrees/implement-119"));
    let moved_to = c.root().join("r42-elsewhere");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!(
            "#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n\
             git -C {repo} worktree remove --force {planned}\n\
             git -C {repo} worktree add -q {moved} implement-119\n",
            repo = r.display(),
            planned = planned.display(),
            moved = moved_to.display()
        ),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-118"), "{}", run.text());
    assert!(moved_to.is_dir() && c.has_branch(&r, "implement-119"), "the moved worktree was touched:\n{}", run.text());
    let want = format!("  {}  moved since the plan, not removed: {} now holds implement-119", planned.display(), moved_to.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_branch_that_moved_into_the_primary_checkout_since_the_plan_is_refused() {
    // The re-check must not use the linked-only lookup: a primary checkout
    // holding the branch would read as no holder, and the cleanup would
    // switch it off the branch and delete the branch.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r43", &["118", "119"]);
    let (first, planned) = (r.join(".claude/worktrees/implement-118"), r.join(".claude/worktrees/implement-119"));
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!(
            "#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n\
             git -C {repo} worktree remove --force {planned}\n\
             git -C {repo} checkout -q implement-119\n",
            repo = r.display(),
            planned = planned.display(),
        ),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!first.exists() && !c.has_branch(&r, "implement-118"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-119"), "the branch the primary checkout holds was deleted:\n{}", run.text());
    let head = c.git_out(&["-C", s(&r), "branch", "--show-current"]);
    assert_eq!(head.trim(), "implement-119", "the primary checkout was moved off it:\n{}", run.text());
    let want = format!("  {}  moved since the plan, not removed: {} now holds implement-119", planned.display(), r.display());
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_branch_with_no_holder_at_all_since_the_plan_still_reaps() {
    // The re-check refuses a holder that is not the planned workspace; no
    // holder at all is the vanished-worktree case and still cleans up.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r44", &["118", "119"]);
    let planned = r.join(".claude/worktrees/implement-119");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(
        &hook,
        &format!("#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\ngit -C {} worktree remove --force {} || true\n", r.display(), planned.display()),
    );

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-119"), "{}", run.text());
    assert!(run.has("reap summary: 2 reaped, 0 skipped"), "{}", run.text());
}

#[test]
fn a_worktree_listing_that_git_cannot_read_refuses_the_recheck_rather_than_reaping() {
    // The reaper's holder lookup must not use `unwrap_or_default()`, which
    // reads a `git worktree list --porcelain` that fails the same as one that
    // succeeded and found no holder, so `reap_one`'s destructive-time
    // re-check would wave the branch through instead of refusing it up front.
    // `git branch -d`'s own "used by worktree" check still catches this
    // particular case — that check reads the worktree's HEAD file directly,
    // not the listing — but only after the run has already skipped the
    // linked-worktree removal step and moved on to deleting the local branch,
    // so what should be a clean, single-line refusal comes out as a `FAILED`
    // row and a non-zero exit instead.
    //
    // A `git worktree list` failure has to be made to fail only that one
    // subcommand: corrupting the repo wholesale (e.g. `.git/HEAD`) also
    // fails `is_merged`'s own git calls in `cleanup_branch`, which then
    // refuses first for an unrelated reason ("not merged") and the test
    // would pass on the unpatched code too, for the wrong mechanism. So the
    // fixture's own `git` stub, not real git, is replaced with a wrapper
    // that fails only `worktree list --porcelain`, and only once a marker a
    // pre-push hook drops mid-run exists — same timing as the "moved since
    // the plan" fixtures above, but scoped to this one subcommand.
    let c = Cleanup::new();
    let real_git = support::cleanup::which("git");
    let marker = c.root().join("worktree-list-broken");
    replace_git_with(
        &c,
        "full",
        format!(
            "#!/bin/sh\ncase \" $* \" in\n  *' worktree list --porcelain '*)\n    [ -e \"{marker}\" ] && {{ echo 'fatal: listing refused' >&2; exit 1; }}\n    ;;\nesac\nexec \"{real_git}\" \"$@\"\n",
            marker = marker.display(),
            real_git = real_git.display()
        ),
    );

    let r = reap_repo(&c, "r45", &["118", "119"]);
    let planned = r.join(".claude/worktrees/implement-119");
    let hook = r.join(".git/hooks/pre-push");
    write_executable(&hook, &format!("#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n: > \"{}\"\n", marker.display()));

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(c.has_branch(&r, "implement-119"), "the branch was deleted despite a listing git could not read:\n{}", run.text());
    assert!(planned.is_dir(), "the worktree was removed despite a listing git could not read:\n{}", run.text());
    // The refusal carries git's own words, not just "failed".
    let want = format!(
        "  {}  could not list worktrees, not removed: git worktree list failed in {}: fatal: listing refused (refused at removal)",
        planned.display(),
        r.display()
    );
    assert!(run.has(&want), "{}", run.text());
    assert!(run.has("reap summary: 1 reaped, 1 skipped"), "{}", run.text());
}

#[test]
fn a_workspace_whose_path_resolves_outside_the_repo_is_not_a_candidate() {
    // git resolves a worktree's path when it registers it, so `git worktree
    // add` through a symlink under .claude/worktrees/ records the outside
    // path; this test states the boundary, and the containment check
    // resolving both sides keeps it true if git's own spelling ever changes.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r43", &["120"]);
    let outside = c.root().join("r43-outside");
    std::fs::create_dir_all(&outside).unwrap();
    c.mk_implement_branch(&r, "121");
    std::os::unix::fs::symlink(&outside, r.join(".claude/worktrees/link")).unwrap();
    c.worktree_add(&r, &[s(&r.join(".claude/worktrees/link/implement-121")), "implement-121"]);

    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok && run.has("reap plan: 1 implement-* workspace(s) under"), "{}", run.text());
    assert!(outside.join("implement-121").is_dir() && c.has_branch(&r, "implement-121"), "{}", run.text());
    assert!(!run.has("implement-121"), "{}", run.text());
    assert!(!r.join(".claude/worktrees/implement-120").exists(), "{}", run.text());
}

#[test]
fn a_workspace_whose_directory_is_already_gone_still_has_its_branch_cleaned_up() {
    // resolved_under falls back to the parent for exactly this: git still
    // registers a workspace whose folder was deleted by hand, and it is
    // still a candidate.
    let c = Cleanup::new();
    let r = reap_repo(&c, "r44", &["122"]);
    let wt = r.join(".claude/worktrees/implement-122");
    std::fs::remove_dir_all(&wt).unwrap();
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.has_branch(&r, "implement-122"), "{}", run.text());
    assert!(run.has(&format!("  {}  reaped", wt.display())), "{}", run.text());
}

#[test]
fn a_script_written_while_sibling_threads_spawn_still_executes() {
    // A forked child holds every open fd until its own exec; a script being
    // written at that moment is "text file busy" to anyone who execs it, and
    // merge-cleanup then reads its fake `git` as failed.
    let c = Cleanup::new();
    let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let spawners: Vec<_> = (0..4)
        .map(|_| {
            let stop = stop.clone();
            std::thread::spawn(move || {
                while !stop.load(std::sync::atomic::Ordering::Relaxed) {
                    spawn(std::process::Command::new("true").stdin(std::process::Stdio::null())).unwrap().wait().unwrap();
                }
            })
        })
        .collect();
    let mut failures = Vec::new();
    for i in 0..400 {
        let script = c.root().join(format!("fake-{i}"));
        // Padded so the file stays open for writing long enough for a fork on
        // another thread to land inside the write.
        write_executable(&script, &format!("#!/bin/sh\n# {}\nexit 0\n", "x".repeat(2 << 20)));
        match spawn(&mut std::process::Command::new(&script)) {
            Ok(mut child) => {
                child.wait().unwrap();
            }
            Err(e) => failures.push(format!("{i}: {e}")),
        }
    }
    stop.store(true, std::sync::atomic::Ordering::Relaxed);
    for t in spawners {
        t.join().unwrap();
    }
    assert!(failures.is_empty(), "{failures:?}");
}

/// The repo declares `line` in its AGENTS.md, and git ignores `out/`,
/// `*.egg-info/`, `.scratch/` and `keep.log` (it overwrites `.git/info/exclude`),
/// the shape a repo like sudokumaker-custom-constraints writes in prose today.
fn declare_discardable_and_ignore(r: &std::path::Path, line: &str) {
    std::fs::write(r.join("AGENTS.md"), format!("## Notes\n\n{line}\n")).unwrap();
    std::fs::write(r.join(".git/info/exclude"), "out/\n*.egg-info/\n.scratch/\nkeep.log\n").unwrap();
}

/// A second repo at `other` with its own identity and one commit, whose
/// worktrees a test nests inside a workspace of the first.
fn init_other_repo(c: &Cleanup, other: &std::path::Path) {
    c.git_ok(&["init", "-q", "-b", "main", s(other)]);
    support::identity::fixture_identity_via(&support::cleanup::output, other, c.tmp.path());
    c.git_ok(&["-C", s(other), "commit", "-q", "--allow-empty", "-m", "base"]);
}

#[test]
fn ignored_paths_the_repo_declares_discardable_are_removed_without_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326a", "implement-1326a");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`, `*.egg-info`");
    std::fs::create_dir_all(wt.join("out/deep")).unwrap();
    std::fs::write(wt.join("out/deep/a.bin"), "x\n").unwrap();
    std::fs::create_dir_all(wt.join("pkg.egg-info")).unwrap();
    std::fs::write(wt.join("pkg.egg-info/PKG-INFO"), "x\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has("discarding 2 declared-discardable file(s)"), "{}", run.text());
}

#[test]
fn an_ignored_file_outside_the_declared_list_still_refuses() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326b", "implement-1326b");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    std::fs::create_dir_all(wt.join("out")).unwrap();
    std::fs::write(wt.join("out/a.bin"), "x\n").unwrap();
    std::fs::write(wt.join("keep.log"), "evidence\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    let want = format!("merge-cleanup: refusing to remove {} — 1 ignored file(s) would be lost: keep.log (--discard overrides)", wt.display());
    assert!(!run.ok && run.stderr.contains(&want), "{}", run.text());
    assert!(wt.join("out/a.bin").is_file(), "{}", run.text());
}

#[test]
fn a_declaration_naming_git_or_scratch_discards_nothing_extra() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r1326c", "implement-1326c");
    declare_discardable_and_ignore(&r, "**Discardable**: `.scratch/`, `*`, `.git`");
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
    std::fs::write(wt.join("keep.log"), "kept\n").unwrap();
    // Unlanded, so scratch has no landing to go under; `*` must not take keep.log either.
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && run.stderr.contains(".scratch/evidence.log") && run.stderr.contains("keep.log"), "{}", run.text());
    assert!(wt.join(".scratch/evidence.log").is_file() && wt.join("keep.log").is_file(), "{}", run.text());
}

fn registered_names(c: &Cleanup, repo: &std::path::Path) -> String {
    c.git_out(&["-C", s(repo), "worktree", "list", "--porcelain"])
}

#[test]
fn a_clean_registered_worktree_nested_in_scratch_is_removed_with_its_parent() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326d", "implement-1326d");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    // The line, not the registration: the run's later `worktree prune` clears
    // a same-repo registration whether or not the nested removal ran.
    assert!(run.has(&format!("removing the nested worktree at {}", nested.display())), "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_clean_worktree_of_another_repo_nested_in_a_workspace_is_removed_too() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326e", "implement-1326e");
    std::fs::write(r.join(".git/info/exclude"), ".claude/worktrees/\n").unwrap();
    // Not `mkfixture`: it rewrites the shared fake-gh PR-head record for
    // `caneff/merged-one`, so the run reads "not merged" whenever the two
    // tips differ (they differ only when a second boundary ticks over).
    let other = c.root().join("r1326e-other");
    init_other_repo(&c, &other);
    let nested = wt.join(".claude/worktrees/qqrr");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("qqrr"), "{}", registered_names(&c, &other));
}

#[test]
fn a_nested_worktree_holding_uncommitted_work_refuses_until_discard() {
    // Outside `.scratch/`, so a landing does not discard it unasked.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326f", "implement-1326f");
    let nested = wt.join("timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    std::fs::write(nested.join("result.txt"), "3.2s\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("timing/result.txt"), "{}", run.text());
    assert!(nested.join("result.txt").is_file() && wt.exists(), "{}", run.text());

    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_nested_worktree_in_scratch_with_uncommitted_work_is_discarded_and_named_when_landed() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326l", "implement-1326l");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    std::fs::write(nested.join("result.txt"), "3.2s\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    let listed: Vec<&str> = run.stdout.lines().filter(|l| l.starts_with("  .scratch/")).collect();
    assert_eq!(listed, vec!["  .scratch/timing/"], "{}", run.text());
    assert!(!registered_names(&c, &r).contains("timing"), "{}", registered_names(&c, &r));
}

#[test]
fn a_dry_run_reports_no_blocker_for_a_clean_nested_worktree() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326g", "implement-1326g");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    c.worktree_add(&r, &["--detach", s(&wt.join(".scratch/timing")), "origin/main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--dry-run"], &[]);
    assert_eq!(blocker_lines(&run), vec!["blockers: none".to_string()], "{}", run.text());
    assert!(wt.join(".scratch/timing").is_dir(), "{}", run.text());
}

#[test]
fn a_glob_declaration_cannot_reach_scratch() {
    for decl in [".*", ".scr*", "*h"] {
        let c = Cleanup::new();
        let (r, wt) = unlanded_workspace(&c, "r1326h", "implement-1326h");
        declare_discardable_and_ignore(&r, &format!("**Discardable**: `{decl}`"));
        std::fs::create_dir_all(wt.join(".scratch")).unwrap();
        std::fs::write(wt.join(".scratch/evidence.log"), "kept\n").unwrap();
        let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
        assert!(!run.ok && wt.join(".scratch/evidence.log").is_file(), "{decl}: {}", run.text());
    }
}

#[test]
fn a_declared_name_does_not_discard_beneath_scratch() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r1326i", "implement-1326i");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    // Only `out/` is ignored, so git lists `.scratch/out/` itself.
    std::fs::write(r.join(".git/info/exclude"), "out/\n").unwrap();
    std::fs::create_dir_all(wt.join(".scratch/out")).unwrap();
    std::fs::write(wt.join(".scratch/out/evidence.log"), "kept\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && wt.join(".scratch/out/evidence.log").is_file(), "{}", run.text());
}

#[test]
fn a_copied_worktree_is_files_not_a_nested_worktree() {
    // A byte copy of a worktree keeps its `.git` pointer but is registered
    // nowhere: removing it as a worktree fails, so it must stay plain files.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326j", "implement-1326j");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let real = c.root().join("r1326j-real");
    c.worktree_add(&r, &["--detach", s(&real), "origin/main"]);
    std::fs::create_dir_all(wt.join(".scratch")).unwrap();
    let copy = wt.join(".scratch/copy");
    assert!(support::cleanup::output(std::process::Command::new("cp").args(["-a", s(&real), s(&copy)])).unwrap().status.success());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    let listed: Vec<&str> = run.stdout.lines().filter(|l| l.starts_with("  .scratch/")).collect();
    assert_eq!(listed, vec!["  .scratch/copy/"], "{}", run.text());
}

#[test]
fn a_locked_nested_worktree_refuses_until_discard() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326k", "implement-1326k");
    std::fs::write(r.join(".git/info/exclude"), ".scratch/\n").unwrap();
    let nested = wt.join(".scratch/timing");
    c.worktree_add(&r, &["--detach", s(&nested), "origin/main"]);
    c.git_ok(&["-C", s(&r), "worktree", "lock", s(&nested)]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("could not remove the nested worktree"), "{}", run.text());
    assert!(wt.is_dir() && nested.is_dir(), "{}", run.text());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", "--discard"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
}

#[test]
fn a_worktree_of_another_repo_under_a_declared_path_is_removed_and_unregistered() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326l", "implement-1326l");
    declare_discardable_and_ignore(&r, "**Discardable**: `out/`");
    let other = c.root().join("r1326l-other");
    init_other_repo(&c, &other);
    let nested = wt.join("out/qqrr");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    std::fs::write(nested.join("notes.txt"), "unsaved\n").unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("out/qqrr/notes.txt") && nested.is_dir(), "{}", run.text());
    std::fs::remove_file(nested.join("notes.txt")).unwrap();
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("qqrr"), "{}", registered_names(&c, &other));
}

#[test]
fn a_clean_nested_worktree_in_an_untracked_directory_is_removed_with_its_parent() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1326m", "implement-1326m");
    let other = c.root().join("r1326m-other");
    init_other_repo(&c, &other);
    let nested = wt.join("timing");
    c.worktree_add(&other, &["--detach", s(&nested), "main"]);
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(!registered_names(&c, &other).contains("timing"), "{}", registered_names(&c, &other));
}

/// A slice of spec 900 at `implement-<n>`, held by a linked worktree under the
/// repo's `.claude/worktrees/`, as a dispatched slice's workspace is.
fn slice_workspace(c: &Cleanup, rel: &str, n: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    c.mk_slice_branch(&r, n, "900");
    let wt = r.join(".claude/worktrees").join(format!("implement-{n}"));
    c.worktree_add(&r, &[s(&wt), &format!("implement-{n}")]);
    (r, wt)
}

fn assert_refused(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path, n: &str, run: &support::cleanup::Run) {
    assert!(!run.ok && run.stderr.contains(&format!("implement-{n} is not merged")), "{}", run.text());
    assert!(wt.exists() && c.has_branch(r, &format!("implement-{n}")), "{}", run.text());
}

#[test]
fn a_slice_merged_into_its_integration_branch_is_cleaned_up() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s1", "71");
    let tip = c.rev(&r, "implement-71");
    c.squash_into(&r, "implement-71", "spec-900");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-71"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-71"), "{}", run.text());
    assert!(!c.has_branch(&c.root().join("s1.origin.git"), "implement-71"), "remote branch survived");
    let short = c.git_out(&["-C", s(&r), "rev-parse", "--short", &tip]);
    assert_eq!(c.rev(&r, &format!("refs/deleted/implement-71@{short}")), tip);
}

#[test]
fn a_slice_merged_nowhere_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s2", "72");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-72"], &[]);
    assert_refused(&c, &r, &wt, "72", &run);
}

#[test]
fn a_lone_ticket_merged_only_into_an_integration_branch_is_refused() {
    // No recorded base: a PR into spec-900 is not this branch's landing,
    // and the refusal says which PR GitHub shows merged, and where.
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s3", "73");
    c.git_ok(&["-C", s(&r), "config", "--unset", "branch.implement-73.base"]);
    c.squash_into(&r, "implement-73", "spec-900");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-73"], &[]);
    assert_refused(&c, &r, &wt, "73", &run);
    assert!(
        run.stderr.contains("PR #7 merged implement-73 into spec-900, which is not main, and implement-73 has no recorded spec base"),
        "{}",
        run.text()
    );
}

#[test]
fn a_slice_merged_into_another_specs_branch_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s4", "74");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "main:spec-901"]);
    c.squash_into(&r, "implement-74", "spec-901");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-74"], &[]);
    assert_refused(&c, &r, &wt, "74", &run);
    assert!(run.stderr.contains("into spec-901, which is neither main nor its recorded base spec-900"), "{}", run.text());
}

#[test]
fn a_recorded_base_that_names_no_integration_branch_is_no_slice() {
    // `spec-<digits>` is the only base dispatch records; any other value is a
    // key set by hand, and a PR into it is not a landing.
    for (n, base) in [("75", "feature-x"), ("79", "spec-x")] {
        let c = Cleanup::new();
        let (r, wt) = slice_workspace(&c, &format!("s5-{n}"), n);
        c.git_ok(&["-C", s(&r), "push", "-q", "origin", &format!("main:{base}")]);
        c.git_ok(&["-C", s(&r), "config", &format!("branch.implement-{n}.base"), base]);
        c.squash_into(&r, &format!("implement-{n}"), base);
        let run = c.mc(Tools::Full, &["--repo", s(&r), &format!("implement-{n}")], &[]);
        assert_refused(&c, &r, &wt, n, &run);
    }
}

#[test]
fn without_gh_a_slice_on_origin_spec_is_cleaned_and_a_lone_ticket_there_is_refused() {
    let c = Cleanup::new();
    let (r, wt) = slice_workspace(&c, "s6", "76");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "implement-76:spec-900"]);
    c.git_ok(&["-C", s(&r), "config", "--unset", "branch.implement-76.base"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-76"], &[]);
    assert_refused(&c, &r, &wt, "76", &run);

    c.git_ok(&["-C", s(&r), "config", "branch.implement-76.base", "spec-900"]);
    let run = c.mc(Tools::NoGh, &["--repo", s(&r), "implement-76"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "implement-76"), "{}", run.text());
}

#[test]
fn a_slice_landing_clears_its_open_tickets_claim_and_leaves_it_open() {
    // The integration PR into main closes the slice ticket later; the claim
    // is over now.
    let c = Cleanup::new();
    let (r, _wt) = slice_workspace(&c, "s7", "77");
    c.squash_into(&r, "implement-77", "spec-900");
    let run = c.mc(
        Tools::Full,
        &["--repo", s(&r), "implement-77"],
        &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "caneff")],
    );
    assert!(run.ok, "{}", run.text());
    assert!(run.has("clearing #77's in-progress label and assignee"), "{}", run.text());
    assert!(c.calls().contains("gh issue edit 77 --repo"), "{}", c.calls());
    assert!(c.calls().contains("--remove-label in-progress") && c.calls().contains("--remove-assignee caneff"), "{}", c.calls());
    assert!(!c.calls().contains("issue close") && !c.calls().contains("--state closed"), "{}", c.calls());
}

#[test]
fn a_slice_landing_leaves_another_open_tickets_claim_alone() {
    // Only the slice's own ticket is cleared while open: any other ticket
    // its PR names is still someone's claim until it closes.
    let c = Cleanup::new();
    let (r, _wt) = slice_workspace(&c, "s9", "80");
    c.squash_into(&r, "implement-80", "spec-900");
    c.record_pr_closes("7", &["81"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-80"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(c.calls().contains("gh issue edit 80 --repo"), "{}", c.calls());
    assert!(!c.calls().contains("gh issue edit 81"), "{}", c.calls());
}

#[test]
fn a_lone_tickets_open_claim_is_still_left_alone_after_a_main_merge() {
    // The slice rule is the recorded base's, not every implement branch's.
    let c = Cleanup::new();
    let r = c.mkfixture("s8");
    c.mk_implement_branch(&r, "78");
    c.git_ok(&["-C", s(&r), "config", "branch.implement-78.base", "spec-900"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-78"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress")]);
    assert!(run.ok, "{}", run.text());
    assert!(!c.calls().contains("gh issue edit 78"), "{}", c.calls());
}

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

/// `implement-<n>` cut from main at once and pushed, with `commits` commits
/// of its own and no merged PR recorded for it.
fn mk_unmerged_branch(c: &Cleanup, r: &std::path::Path, n: &str, commits: usize) {
    let d = s(r);
    let b = format!("implement-{n}");
    c.git_ok(&["-C", d, "checkout", "-q", "-b", &b, "main"]);
    for i in 0..commits {
        std::fs::write(r.join(format!("moot-{n}-{i}")), "x\n").unwrap();
        c.git_ok(&["-C", d, "add", "."]);
        c.git_ok(&["-C", d, "commit", "-qm", &format!("work {i}")]);
    }
    c.git_ok(&["-C", d, "push", "-q", "-u", "origin", &b]);
    c.git_ok(&["-C", d, "checkout", "-q", "main"]);
}

const CLOSED_CLAIMED: &[(&str, &str)] = &[("GH_STATE", "CLOSED"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "")];

#[test]
fn a_moot_branch_with_no_commits_ahead_is_deleted_unasked() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1545a");
    mk_unmerged_branch(&c, &r, "1545", 0);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-1545"], CLOSED_CLAIMED);
    assert!(run.ok, "{}", run.text());
    assert!(run.has("#1545 is closed and implement-1545 has no commits ahead of main"), "{}", run.text());
    assert!(!c.has_branch(&r, "implement-1545"), "{}", run.text());
}

#[test]
fn a_moot_branch_with_a_commit_ahead_is_still_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1545b");
    mk_unmerged_branch(&c, &r, "1546", 1);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-1546"], CLOSED_CLAIMED);
    assert!(!run.ok && run.stderr.contains("implement-1546 is not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-1546"), "{}", run.text());
}

#[test]
fn an_open_ticket_with_no_commits_ahead_is_still_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1545c");
    mk_unmerged_branch(&c, &r, "1547", 0);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "implement-1547"], &[("GH_STATE", "OPEN"), ("GH_LABELS", "in-progress"), ("GH_ASSIGNEES", "")]);
    assert!(!run.ok && run.stderr.contains("implement-1547 is not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-1547"), "{}", run.text());
}

#[test]
fn a_slice_moot_branch_is_judged_against_its_spec_base() {
    // One commit lands on spec-9, and the slice sits on it: ahead of main by
    // that commit, ahead of its recorded base by none.
    let c = Cleanup::new();
    let r = c.mkfixture("r1545d");
    let d = s(&r);
    c.git_ok(&["-C", d, "checkout", "-q", "-b", "spec-9", "main"]);
    std::fs::write(r.join("spec-work"), "x\n").unwrap();
    c.git_ok(&["-C", d, "add", "."]);
    c.git_ok(&["-C", d, "commit", "-qm", "spec work"]);
    c.git_ok(&["-C", d, "push", "-q", "origin", "spec-9"]);
    c.git_ok(&["-C", d, "branch", "implement-1548", "spec-9"]);
    c.git_ok(&["-C", d, "config", "branch.implement-1548.base", "spec-9"]);
    c.git_ok(&["-C", d, "checkout", "-q", "main"]);
    let run = c.mc(Tools::Full, &["--repo", d, "implement-1548"], CLOSED_CLAIMED);
    assert!(run.ok && run.has("no commits ahead of spec-9"), "{}", run.text());
    assert!(!c.has_branch(&r, "implement-1548"), "{}", run.text());
}

#[test]
fn a_moot_branch_whose_pushed_copy_holds_commits_is_refused() {
    // Local branch reset to main, origin still holds the work: deleting the
    // remote would lose commits no refs/deleted record covers.
    let c = Cleanup::new();
    let r = c.mkfixture("r1545h");
    let d = s(&r);
    mk_unmerged_branch(&c, &r, "1549", 1);
    c.git_ok(&["-C", d, "branch", "-f", "implement-1549", "main"]);
    let run = c.mc(Tools::Full, &["--repo", d, "implement-1549"], CLOSED_CLAIMED);
    assert!(!run.ok && run.stderr.contains("implement-1549 is not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "implement-1549"), "{}", run.text());
    assert!(c.git_out(&["-C", d, "ls-remote", "origin", "implement-1549"]).contains("refs/heads/implement-1549"));
}

#[test]
fn reap_removes_a_moot_workspace_and_keeps_one_with_a_commit() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1545i");
    let d = s(&r);
    mk_unmerged_branch(&c, &r, "1550", 0);
    mk_unmerged_branch(&c, &r, "1551", 1);
    let wt0 = r.join(".claude/worktrees/implement-1550");
    let wt1 = r.join(".claude/worktrees/implement-1551");
    c.worktree_add(&r, &[s(&wt0), "implement-1550"]);
    c.worktree_add(&r, &[s(&wt1), "implement-1551"]);
    let run = c.mc(Tools::Full, &["--repo", d, "--reap", "--yes"], CLOSED_CLAIMED);
    assert!(!wt0.exists() && !c.has_branch(&r, "implement-1550"), "{}", run.text());
    assert!(wt1.exists() && c.has_branch(&r, "implement-1551"), "{}", run.text());
}

#[test]
fn a_live_session_refusal_prints_no_discard_line_and_keeps_the_scratch() {
    // The listing names files that went; a removal a live session refuses
    // took none of them.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1699b", "implement-1699b");
    ignored_dirs(&r, &wt, &[".scratch"]);
    c.session("r1699b", &format!(r#"{{"pid":{},"cwd":"{}","procStart":"{}"}}"#, me(), wt.display(), me_start()));
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("a live session is in it"), "{}", run.text());
    assert!(!run.stdout.contains("scratch file(s)") && wt.join(".scratch/x").is_file(), "{}", run.text());
}

#[test]
fn a_scratch_file_that_appears_late_on_a_landed_branch_is_discarded_and_named() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1699c", "implement-1699c");
    ignored_dirs(&r, &wt, &[".scratch"]);
    let late = wt.join(".scratch/late.log");
    let run = mc_with_late(&c, &r, &[], &format!("echo x > '{}'", late.display()));
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has("discarded 2 scratch file(s)") && run.has("  .scratch/late.log"), "{}", run.text());
}

#[test]
fn a_scratch_file_that_appears_late_on_an_unlanded_branch_refuses_even_with_discard() {
    let c = Cleanup::new();
    let (r, wt) = unlanded_workspace(&c, "r1699d", "implement-1699d");
    ignored_dirs(&r, &wt, &[".scratch"]);
    let late = wt.join(".scratch/late.log");
    let run = c.mc(
        Tools::NoHerdr,
        &["--repo", s(&r), "caneff/open-one", "--force", "--discard"],
        &[("MERGE_CLEANUP_AFTER_GUARDS", &format!("echo x > '{}'", late.display()))],
    );
    assert!(!run.ok && run.stderr.contains(".scratch/late.log") && late.is_file(), "{}", run.text());
}

#[test]
fn reap_removes_a_landed_workspace_holding_scratch() {
    let c = Cleanup::new();
    let r = reap_repo(&c, "r1699e", &["101"]);
    let wt = r.join(".claude/worktrees/implement-101");
    ignored_dirs(&r, &wt, &[".scratch"]);
    let run = c.mc(Tools::Full, &["--reap", "--repo", s(&r), "--yes"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("  {}  reaped", wt.display())), "{}", run.text());
}

#[test]
fn reap_holds_a_no_commit_workspace_holding_scratch_instead_of_failing() {
    // Not landed, so its scratch is not discarded; the plan must say so
    // rather than promise a removal the guard then refuses.
    let c = Cleanup::new();
    let r = c.mkfixture("r1699f");
    mk_unmerged_branch(&c, &r, "1550", 0);
    let wt = r.join(".claude/worktrees/implement-1550");
    c.worktree_add(&r, &[s(&wt), "implement-1550"]);
    ignored_dirs(&r, &wt, &[".scratch"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "--reap", "--yes"], CLOSED_CLAIMED);
    assert!(run.ok && run.has(&format!("  {}  dirty, not removed", wt.display())), "{}", run.text());
    assert!(wt.join(".scratch/x").is_file() && c.has_branch(&r, "implement-1550"), "{}", run.text());
}

#[test]
fn hypothesis_is_a_cache_removed_with_the_worktree() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1545e", "implement-1545");
    ignored_dirs(&r, &wt, &[".hypothesis"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(run.ok && !wt.exists(), "{}", run.text());
    assert!(run.has(&format!("discarding 1 cache file(s) in {}: .hypothesis/", wt.display())), "{}", run.text());
}

#[test]
fn an_ignored_name_refusal_names_the_discardable_line_as_the_fix() {
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r1545f", "implement-1546");
    ignored_dirs(&r, &wt, &["graph-cache"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("(--discard overrides)"), "{}", run.text());
    assert!(run.stderr.contains("**Discardable**:"), "{}", run.text());
}

#[test]
fn a_scratch_refusal_does_not_offer_the_discardable_line() {
    // .scratch/ is evidence, never something to declare discardable.
    let c = Cleanup::new();
    let (r2, wt2) = unlanded_workspace(&c, "r1545g", "implement-1547");
    ignored_dirs(&r2, &wt2, &[".scratch"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r2), "caneff/open-one", "--force"], &[]);
    assert!(!run.ok && !run.stderr.contains("**Discardable**:"), "{}", run.text());
}

/// `gh pr update-branch` merges the base into the PR's remote branch, so the
/// merged PR's head is a commit the local branch has never seen. This pushes
/// one commit onto origin's copy of `b` from a second clone and records the
/// new origin head as merged PR 7 into main.
fn move_remote_head(c: &support::cleanup::Cleanup, repo: &std::path::Path, b: &str) {
    let other = c.root().join("updater");
    let (o, origin) = (s(&other), c.root().join("r1.origin.git"));
    c.git_ok(&["clone", "-q", s(&origin), o]);
    c.git_ok(&["-C", o, "checkout", "-q", b]);
    std::fs::write(other.join("g"), "from update-branch\n").unwrap();
    c.git_ok(&["-C", o, "add", "g"]);
    support::identity::fixture_identity_via(&support::cleanup::output, &other, c.tmp.path());
    c.git_ok(&["-C", o, "commit", "-qm", "update branch"]);
    c.git_ok(&["-C", o, "push", "-q", "origin", b]);
    let head = c.rev(&other, "HEAD");
    std::fs::write(c.pr_heads().join(b.replace('/', "__")), format!("7 {head} main")).unwrap();
    assert_ne!(c.rev(repo, b), head);
}

#[test]
fn a_local_tip_that_is_an_ancestor_of_the_merged_prs_head_counts_as_merged() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    move_remote_head(&c, &r, "caneff/open-one");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(run.ok && !run.has("--force"), "{}", run.text());
    assert!(!c.has_branch(&r, "caneff/open-one"));
    assert!(!c.has_branch(&c.root().join("r1.origin.git"), "caneff/open-one"), "remote branch survived");
}

#[test]
fn a_local_tip_with_a_commit_the_merged_prs_head_lacks_is_still_refused() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    move_remote_head(&c, &r, "caneff/open-one");
    c.git_ok(&["-C", s(&r), "checkout", "-q", "caneff/open-one"]);
    std::fs::write(r.join("h"), "local only\n").unwrap();
    c.git_ok(&["-C", s(&r), "add", "h"]);
    c.git_ok(&["-C", s(&r), "commit", "-qm", "unpushed"]);
    c.git_ok(&["-C", s(&r), "checkout", "-q", "main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/open-one"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/open-one"));
}

fn evidence_workspace(c: &Cleanup, rel: &str) -> (std::path::PathBuf, std::path::PathBuf, std::path::PathBuf) {
    let (r, wt) = lane_workspace(c, rel, "implement-2141");
    std::fs::write(r.join(".git/info/exclude"), "e2e-artifacts/\nbuild/\n").unwrap();
    std::fs::create_dir_all(wt.join("e2e-artifacts/shots")).unwrap();
    std::fs::write(wt.join("e2e-artifacts/a.png"), "a\n").unwrap();
    std::fs::write(wt.join("e2e-artifacts/shots/b.png"), "b\n").unwrap();
    let kept = r.join("e2e-artifacts/implement-2141-worktree");
    (r, wt, kept)
}

const KEEP: &str = "--keep-e2e-artifacts";

#[test]
fn keep_moves_e2e_evidence_into_the_primary_checkout_and_removes_the_worktree() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "a\n", "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("shots/b.png")).unwrap(), "b\n", "{}", run.text());
    assert!(run.has("kept 2 ignored file(s)"), "{}", run.text());
    assert!(!wt.exists() && !c.has_branch(&r, "caneff/merged-one"), "{}", run.text());
}

#[test]
fn without_the_flag_the_same_workspace_still_refuses_and_keeps_nothing() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41b");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("2 ignored file(s) would be lost"), "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn a_dry_run_names_the_move_leaves_the_files_and_lists_no_blocker_for_them() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41c");
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP, "--dry-run"], &[]);
    assert!(run.ok && run.has("would keep 2 ignored file(s)"), "{}", run.text());
    assert_eq!(blocker_lines(&run), vec!["blockers: none".to_string()], "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_refuses_rather_than_overwrite_a_file_already_kept() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41d");
    std::fs::create_dir_all(&kept).unwrap();
    std::fs::write(kept.join("a.png"), "older\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("already exists; nothing was moved"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "older\n");
    assert!(wt.join("e2e-artifacts/a.png").is_file() && wt.join("e2e-artifacts/shots/b.png").is_file(), "{}", run.text());
}

#[test]
fn keep_moves_nothing_while_an_untracked_file_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41e");
    std::fs::write(wt.join("untracked.txt"), "work\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("1 untracked"), "{}", run.text());
    assert!(wt.join("untracked.txt").is_file() && wt.join("e2e-artifacts/a.png").is_file(), "{}", run.text());
    assert!(!r.join("e2e-artifacts").exists(), "evidence moved out of a worktree that was kept: {}", run.text());
}

#[test]
fn keep_with_discard_keeps_the_evidence_and_discards_the_rest() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41g");
    std::fs::write(wt.join("untracked.txt"), "work\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP, "--discard"], &[]);
    assert!(run.ok, "{}", run.text());
    assert!(kept.join("a.png").is_file() && kept.join("shots/b.png").is_file(), "evidence was discarded: {}", run.text());
    assert!(!wt.exists(), "{}", run.text());
}

#[test]
fn keep_leaves_an_ignored_file_outside_e2e_artifacts_refusing() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41h");
    std::fs::create_dir_all(wt.join("build")).unwrap();
    std::fs::write(wt.join("build/out.so"), "x\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one", KEEP], &[]);
    assert!(!run.ok && run.stderr.contains("1 ignored file(s) would be lost: build/out.so"), "{}", run.text());
    assert!(wt.join("build/out.so").is_file() && wt.join("e2e-artifacts/a.png").is_file(), "{}", run.text());
    assert!(!r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_moves_nothing_when_a_file_appearing_after_the_guards_refuses_the_removal() {
    let c = Cleanup::new();
    let (r, wt, _) = evidence_workspace(&c, "r41i");
    let late = format!("echo late > '{}'", wt.join("late.txt").display());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", KEEP], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(wt.join("late.txt").is_file(), "the failpoint did not run: {}", run.text());
    assert!(!run.ok && run.stderr.contains("appeared after the guards passed"), "{}", run.text());
    assert!(wt.join("e2e-artifacts/a.png").is_file() && !r.join("e2e-artifacts").exists(), "{}", run.text());
}

#[test]
fn keep_keeps_a_file_that_appears_at_a_kept_path_after_the_guards() {
    let c = Cleanup::new();
    let (r, wt, kept) = evidence_workspace(&c, "r41j");
    let late = format!("echo late > '{}'", wt.join("e2e-artifacts/a.png").display());
    let run = c.mc(Tools::NoHerdr, &["--repo", s(&r), "caneff/merged-one", KEEP], &[("MERGE_CLEANUP_AFTER_GUARDS", &late)]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(std::fs::read_to_string(kept.join("a.png")).unwrap(), "late\n", "the late write was lost: {}", run.text());
}

#[test]
fn keep_takes_one_branch_not_a_sweep_or_a_reap() {
    let c = Cleanup::new();
    let r = c.mkfixture("r41f");
    for mode in ["--sweep", "--reap"] {
        let run = c.mc(Tools::Full, &["--repo", s(&r), mode, KEEP], &[]);
        assert!(!run.ok && run.stderr.contains(&format!("{KEEP} takes one branch, not {mode}")), "{}", run.text());
    }
}

#[test]
fn a_branch_still_at_its_fork_point_is_not_merged_by_a_prs_head_that_contains_it() {
    // A fresh branch is an ancestor of every commit past it; the ancestor
    // case of a merged PR's head must not read that as a landing.
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    c.git_ok(&["-C", s(&r), "branch", "caneff/fresh", "main"]);
    let head = c.rev(&r, "origin/main");
    std::fs::write(c.pr_heads().join("caneff__fresh"), format!("7 {head} main")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/fresh"], &[]);
    assert!(!run.ok && run.has("not merged"), "{}", run.text());
    assert!(c.has_branch(&r, "caneff/fresh"));
}

/// A skills-repo fixture with both lockfiles, a lane build already recorded at
/// the tip (so the lane rebuild's early return is the path every run takes),
/// and fake `uv` and `npm` that log their arguments and make their tree.
fn mk_tools_repo(c: &Cleanup, rel: &str) -> std::path::PathBuf {
    let r = c.mk_lane_repo(rel, false);
    std::fs::write(r.join("uv.lock"), "uv-1\n").unwrap();
    std::fs::write(r.join("package-lock.json"), "npm-1\n").unwrap();
    let state = c.home().join(".local/state/lane");
    std::fs::create_dir_all(&state).unwrap();
    std::fs::write(state.join("build-sha"), format!("{}\n", c.rev(&r, "origin/main"))).unwrap();
    for (tool, tree) in [("uv", ".venv"), ("npm", "node_modules")] {
        write_executable(
            &c.root().join("full").join(tool),
            &format!("#!/bin/sh\necho \"{tool} $*\" >> \"$HOME/tools.log\"\nif [ -e \"$HOME/{tool}-slow\" ]; then /bin/sleep 2; fi\nif [ -e \"$HOME/{tool}-fails\" ]; then echo '{tool}: registry unreachable' >&2; exit 1; fi\nmkdir -p {tree}\n"),
        );
    }
    r
}

/// Runs one forced cleanup of a fresh branch in `r`, returning the run and
/// what the fake tools were asked for during it.
fn tools_run(c: &Cleanup, r: &std::path::Path, extra: &[&str]) -> (support::cleanup::Run, Vec<String>) {
    let log = c.home().join("tools.log");
    let _ = std::fs::remove_file(&log);
    c.git_ok(&["-C", s(r), "branch", "-f", "caneff/again", "main"]);
    let mut args = vec!["--repo", s(r), "caneff/again", "--force"];
    args.extend_from_slice(extra);
    let run = c.mc(Tools::Full, &args, &[]);
    let mut asked: Vec<String> = std::fs::read_to_string(&log).unwrap_or_default().lines().map(str::to_string).collect();
    asked.sort();
    (run, asked)
}

#[test]
fn a_first_cleanup_installs_both_locked_toolsets_and_the_next_installs_neither() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t1");
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(asked, ["npm ci", "uv sync --locked"], "{}", run.text());
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
}

#[test]
fn each_changed_lockfile_runs_only_its_own_install() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t2");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stdout.contains("uv.lock changed since the last install: running uv sync --locked in"), "{}", run.text());
    std::fs::write(r.join("package-lock.json"), "npm-2\n").unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["npm ci"], "{}", run.text());
}

/// The lockfile arrives by a plain pull before the run starts, so this run's
/// own pull moves nothing.
#[test]
fn a_lockfile_that_landed_before_the_run_still_installs() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t3");
    tools_run(&c, &r, &[]);
    let other = c.root().join("t3-other");
    c.git_ok(&["clone", "-q", s(&c.root().join("t3.origin.git")), s(&other)]);
    support::identity::fixture_identity_via(&support::cleanup::output, &other, c.tmp.path());
    std::fs::write(other.join("uv.lock"), "uv-landed\n").unwrap();
    c.git_ok(&["-C", s(&other), "add", "uv.lock"]);
    c.git_ok(&["-C", s(&other), "commit", "-qm", "lock"]);
    c.git_ok(&["-C", s(&other), "push", "-q", "origin", "main"]);
    std::fs::remove_file(r.join("uv.lock")).unwrap();
    c.git_ok(&["-C", s(&r), "pull", "-q", "--ff-only"]);
    let head = c.rev(&r, "main");
    std::fs::write(c.home().join(".local/state/lane/build-sha"), format!("{head}\n")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(c.rev(&r, "main"), head, "this run's pull moved HEAD");
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

#[test]
fn a_missing_tree_is_installed_whatever_was_recorded() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t4");
    tools_run(&c, &r, &[]);
    std::fs::remove_dir_all(r.join("node_modules")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["npm ci"], "{}", run.text());
    assert!(run.stdout.contains("node_modules records no install of package-lock.json: running npm ci in"), "{}", run.text());
    std::fs::remove_dir_all(r.join(".venv")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

#[test]
fn a_failing_install_is_reported_leaves_no_record_and_is_retried() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t5");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    std::fs::write(c.home().join("uv-fails"), "").unwrap();
    let (run, asked) = tools_run(&c, &r, &["--quiet"]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stderr.contains("uv: registry unreachable"), "{}", run.text());
    assert!(run.stderr.contains("merge-cleanup: uv sync --locked failed"), "{}", run.text());
    // The same lockfile again: a failed run that recorded it would skip this.
    std::fs::remove_file(c.home().join("uv-fails")).unwrap();
    let (run, asked) = tools_run(&c, &r, &["--quiet"]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stdout.contains("running uv sync --locked in"), "{}", run.text());
}

#[test]
fn a_failed_install_leaves_no_older_record_reading_as_current() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t8");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    std::fs::write(c.home().join("uv-fails"), "").unwrap();
    tools_run(&c, &r, &[]);
    // Back to the lockfile that last installed: the failed run left the tree
    // in an unknown state.
    std::fs::write(r.join("uv.lock"), "uv-1\n").unwrap();
    std::fs::remove_file(c.home().join("uv-fails")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

#[test]
fn another_repo_and_a_dry_run_install_nothing() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t6");
    let (run, asked) = tools_run(&c, &r, &["--dry-run"]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
    std::fs::remove_file(r.join("flow/lane-install.sh")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
}

#[test]
fn two_cleanups_at_once_install_into_the_tree_one_at_a_time() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t7");
    std::fs::remove_file(r.join("package-lock.json")).unwrap();
    c.git_ok(&["-C", s(&r), "merge", "-q", "--ff-only", "origin/main"]);
    // Slow enough that an unlocked second run starts its own install before
    // the first has recorded.
    std::fs::write(c.home().join("uv-slow"), "").unwrap();
    for b in ["caneff/a", "caneff/b"] {
        c.git_ok(&["-C", s(&r), "branch", b, "main"]);
    }
    let runs: Vec<_> = std::thread::scope(|scope| {
        let handles: Vec<_> = ["caneff/a", "caneff/b"].map(|b| scope.spawn(|| c.mc(Tools::Full, &["--repo", s(&r), b, "--force"], &[]))).into_iter().collect();
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    for run in &runs {
        assert!(run.ok, "{}", run.text());
    }
    assert_eq!(std::fs::read_to_string(c.home().join("tools.log")).unwrap(), "uv sync --locked\n");
    let waited = runs.iter().filter(|r| r.stdout.contains("waiting for another run's install")).count();
    assert_eq!(waited, 1, "{}\n{}", runs[0].text(), runs[1].text());
}
