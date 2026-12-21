//! Tests: `--sweep`.

use super::*;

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

    assert!(run.line_of("stale, not removed").is_some(), "no stale report: {}", run.text());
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

/// `src/pods` shaped like a repo that lands on `dev` and promotes to `main`:
/// `origin/HEAD` is `dev`, and `main` sits level with it on both sides.
fn dev_default_repo(c: &Cleanup) -> (std::path::PathBuf, std::path::PathBuf) {
    let root = c.root().join("src");
    let r = c.mkfixture("src/pods");
    for args in [&["merge", "-q", "--ff-only", "origin/main"][..], &["push", "-q", "origin", "main:dev"], &["remote", "set-head", "origin", "dev"]] {
        c.git_ok(&[&["-C", s(&r)], args].concat());
    }
    (root, r)
}

/// `b`, one commit of its own, pushed and squash-merged into `dev`.
fn land_on_dev(c: &Cleanup, r: &std::path::Path, b: &str) {
    c.git_ok(&["-C", s(r), "checkout", "-q", "-b", b, "main"]);
    std::fs::write(r.join(b.replace('/', "_")), "x\n").unwrap();
    c.git_ok(&["-C", s(r), "add", "-A"]);
    c.git_ok(&["-C", s(r), "commit", "-qm", b]);
    c.git_ok(&["-C", s(r), "push", "-q", "origin", b]);
    c.git_ok(&["-C", s(r), "checkout", "-q", "main"]);
    c.squash_into(r, b, "dev");
}

fn on_origin(c: &Cleanup, r: &std::path::Path, b: &str) -> bool {
    !c.git_out(&["-C", s(r), "ls-remote", "--heads", "origin", &format!("refs/heads/{b}")]).is_empty()
}

#[test]
fn a_sweep_keeps_a_long_lived_branch_that_is_not_the_default_and_says_why() {
    // `main` here, and every other long-lived shape.
    let c = Cleanup::new();
    let (root, r) = dev_default_repo(&c);
    let others = ["master", "develop", "release-2", "prod-eu"];
    for b in others {
        land_on_dev(&c, &r, b);
    }
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--yes"], &[]);
    assert!(on_origin(&c, &r, "main"), "the sweep deleted origin's main: {}", run.text());
    for b in ["main"].into_iter().chain(others) {
        assert!(c.has_branch(&r, b), "the sweep deleted {b}: {}", run.text());
        assert!(run.has(&format!("  kept pods {b}: a long-lived branch name")), "no kept line for {b}: {}", run.text());
    }
}

#[test]
fn a_sweep_keeps_a_pushed_branch_no_agent_made_and_still_plans_a_landed_agent_branch() {
    let c = Cleanup::new();
    let (root, r) = dev_default_repo(&c);
    let agent = ["implement-123", "spec-9", "prototype/x", "worktree-agent-ab", "worktree/quiet-x", "sandcastle/issue-1"];
    for b in agent.into_iter().chain(["caneff/published"]) {
        land_on_dev(&c, &r, b);
    }
    land_on_dev(&c, &r, "caneff/local-landed");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "--delete", "caneff/local-landed"]);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    let planned = |b: &str| run.stdout.lines().any(|l| l.starts_with(&format!("  pods {b}  ")));
    for b in agent.into_iter().chain(["caneff/local-landed"]) {
        assert!(planned(b), "{b} was not planned: {}", run.text());
    }
    assert!(!planned("caneff/published"), "a pushed non-agent branch was planned: {}", run.text());
    assert!(run.has("  kept pods caneff/published: not an agent's branch name, and origin has it"), "{}", run.text());
}

#[test]
fn a_sweep_keeps_a_non_agent_branch_when_origin_cannot_be_asked() {
    let c = Cleanup::new();
    let (root, r) = dev_default_repo(&c);
    land_on_dev(&c, &r, "caneff/unknown");
    // The slug still reads; the lookup cannot answer.
    let url = c.git(&["-C", s(&r), "remote", "get-url", "origin"]);
    let url = String::from_utf8_lossy(&url.stdout).trim().to_string();
    c.git_ok(&["-C", s(&r), "config", "url.nonexistent/github.com/caneff/gone.git.insteadOf", &url]);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    assert!(run.has("  kept pods caneff/unknown: not an agent's branch name, and origin could not be asked for it"), "{}", run.text());
}

#[test]
fn a_sweep_lists_each_branch_once_when_a_linked_worktree_sits_under_the_root() {
    let c = Cleanup::new();
    let root = c.root().join("src");
    let r = c.mkfixture("src/other");
    // One sorts after the primary checkout, one before it.
    c.worktree_add(&r, &["--detach", s(&root.join("other-wt-x")), "origin/main"]);
    c.worktree_add(&r, &["--detach", s(&root.join("a-other-wt-y")), "origin/main"]);
    c.git_ok(&["-C", s(&r), "branch", "implement-5", "caneff/merged-one"]);
    c.record_pr_head(&r, "implement-5", "implement-5");
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    let rows: Vec<&str> = run.stdout.lines().take_while(|l| *l != "sweep summary").filter(|l| l.contains(" implement-5  ")).collect();
    assert!(rows.len() == 1 && rows[0].starts_with("  other implement-5  "), "implement-5 rows: {rows:?}: {}", run.text());
}

#[test]
fn a_sweep_asks_origin_for_the_exact_branch_not_one_that_ends_like_it() {
    // `git ls-remote origin fix` also matches `caneff/fix`.
    let c = Cleanup::new();
    let (root, r) = dev_default_repo(&c);
    land_on_dev(&c, &r, "fix");
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "--delete", "fix"]);
    c.git_ok(&["-C", s(&r), "push", "-q", "origin", "main:refs/heads/caneff/fix"]);
    let run = c.mc(Tools::Full, &["--sweep", "--root", s(&root), "--dry-run"], &[]);
    assert!(run.stdout.lines().any(|l| l.starts_with("  pods fix  ")), "fix, gone from origin, was not planned: {}", run.text());
}
