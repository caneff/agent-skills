//! Tests: ignored directories, stale siblings, sweeps over dirty worktrees.

use super::*;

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
