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
