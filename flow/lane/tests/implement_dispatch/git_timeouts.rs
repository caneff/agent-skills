//! Every git and gh call is bounded.

use super::*;

/// Installs a `git` on `f`'s scratch PATH, ahead of the real one, that hangs
/// forever on `fetch` and delegates every other subcommand to the real git —
/// so the claim lock's own git calls (rev-parse, worktree list, branch
/// checks) still work and only the fetch stalls.
fn install_hanging_fetch_git(f: &Fixture) {
    let real_git = which("git");
    let script = format!(
        "#!/bin/sh\nfor a in \"$@\"; do\n  if [ \"$a\" = fetch ]; then\n    sleep 30\n    exit 1\n  fi\ndone\nexec {} \"$@\"\n",
        real_git.display()
    );
    let path = f.tmp.path().join("bin/git");
    std::fs::write(&path, script).unwrap();
    let mut perms = std::fs::metadata(&path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&path, perms).unwrap();
}

#[test]
fn a_stalled_fetch_fails_fast_under_the_bound_instead_of_pinning_the_claim_lock() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    install_hanging_fetch_git(&f);
    let scenario = with(&default_scenario(), &[("LANE_FETCH_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(start.elapsed() < std::time::Duration::from_secs(5), "waited {:?} past a 200ms fetch bound", start.elapsed());
    assert!(refused(&out, &f.calls(), &repo, "395", "git fetch"), "{}", out_text(&out));
}

/// Every `.rs` file under `dir`, at any depth.
fn rust_sources(dir: &std::path::Path) -> Vec<std::path::PathBuf> {
    let mut found = Vec::new();
    for entry in std::fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            found.extend(rust_sources(&path));
        } else if path.extension().is_some_and(|x| x == "rs") {
            found.push(path);
        }
    }
    found
}

#[test]
fn no_unbounded_git_or_gh_call_remains_in_implement_dispatchs_reach() {
    // implement-dispatch's own source, plus the two shared modules it calls
    // into for every git/gh subprocess it runs one hop removed
    // (git_origin.rs, issue_state.rs, worktree.rs) — widened past
    // implement-dispatch's own source alone (controller ruling on #849) so
    // this witnesses "no unbounded git/gh call in implement-dispatch" rather
    // than passing because the calls live one file over. Those two modules
    // still expose their plain, unbounded functions for merge-cleanup, which
    // is untouched and out of scope here (a sibling clump owns
    // merge_cleanup.rs) — this test checks only what implement-dispatch's own
    // source calls, never what those modules also expose for another caller.
    // Every module of the binary is read, never `main.rs` alone, and reading
    // none of them fails.
    let manifest = env!("CARGO_MANIFEST_DIR");
    let sources = rust_sources(std::path::Path::new(&format!("{manifest}/src/bin/implement_dispatch")));
    assert!(sources.iter().any(|p| p.ends_with("run/preflight.rs")), "read {} sources, none of them a module below main.rs: {sources:?}", sources.len());
    let dispatch_src: String = sources.iter().map(|p| std::fs::read_to_string(p).unwrap()).collect();
    // Whitespace-insensitive: rustfmt wraps a call like `run_in(\n None,\n
    // "git",` onto several lines, and a patterns-on-one-line match would
    // pass a reverted-to-unbounded call unseen the moment it got
    // reformatted. Every pattern below is written with no whitespace of its
    // own to match a source stripped the same way.
    let stripped: String = dispatch_src.chars().filter(|c| !c.is_whitespace()).collect();

    let unbounded_direct = [
        "quiet_stdout(\"git\"",
        "quiet_stdout(\"gh\"",
        "quiet_ok(\"git\"",
        "quiet_ok(\"gh\"",
        "run(\"git\"",
        "run(\"gh\"",
        "run_in(None,\"git\"",
        "run_in(None,\"gh\"",
        "status(\"git\"",
        "status(\"gh\"",
        "quiet_stderr_ok(\"git\"",
        "quiet_stderr_ok(\"gh\"",
    ];
    for pat in unbounded_direct {
        assert!(!stripped.contains(pat), "implement-dispatch still calls the unbounded helper {pat:?} (whitespace-insensitive)");
    }

    // The shared modules' plain functions are still there, for
    // merge-cleanup; implement-dispatch must call only their `_timeout`
    // siblings. Each pattern's trailing "(" is what keeps it from matching
    // its own `_timeout(`/`_bounded(` sibling as a false positive.
    // `worktree::primary(`: dispatch's own first git call, bounded via
    // `worktree::list_timeout`; `worktree::list` is controller-adopt's and
    // merge-cleanup's, out of scope.
    let unbounded_shared = [
        "git_origin::default_branch(",
        "git_origin::origin_slug(",
        "issue_state::read(",
        "issue_state::body(",
        "worktree::list(",
    ];
    for pat in unbounded_shared {
        assert!(!stripped.contains(pat), "implement-dispatch still calls the unbounded shared function {pat:?}");
    }
}

#[test]
fn a_gh_call_that_hangs_fails_within_its_bound_naming_the_command_instead_of_hanging_forever() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Matches the refusal pass's `gh issue view 395 --repo ... --json
    // state,labels,assignees ...` — the earliest gh call implement-dispatch
    // makes, so nothing past it (the claim, the workspace) can have run.
    let scenario = with(&default_scenario(), &[("GH_HANG", "issue view"), ("LANE_GH_QUERY_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let elapsed = start.elapsed();
    assert_eq!(out.status.code(), Some(75), "a timed-out read is a failed read: {}", out_text(&out));
    assert!(elapsed < std::time::Duration::from_secs(3), "waited {elapsed:?} past a 200ms bound");
    let text = out_text(&out).to_lowercase();
    assert!(text.contains("gh") && text.contains("timed out"), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn a_show_ref_that_hangs_fails_instead_of_being_read_as_branch_absent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Targets exactly the branch-existence check's ref
    // (`refs/heads/implement-395`), not the bare substring "show-ref": this
    // fixture's clone has no `origin/HEAD`, so `default_branch_timeout` makes
    // its own show-ref call to probe for "main" — a broader pattern hangs
    // that call too, and the "timed out" text this test asserts on can come
    // from there instead of from the branch-existence check it means to
    // witness.
    let scenario = with(&default_scenario(), &[("LANE_GIT_QUERY_TIMEOUT_MS", "200")]);
    let start = std::time::Instant::now();
    let out = f.dispatch_with_git_hang(&["--repo", repo.to_str().unwrap(), "395"], &scenario, "refs/heads/implement-395");
    let elapsed = start.elapsed();
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(elapsed < std::time::Duration::from_secs(3), "waited {elapsed:?} past a 200ms bound");
    let text = out_text(&out).to_lowercase();
    assert!(text.contains("show-ref") && text.contains("timed out"), "{}", out_text(&out));
    // The failure must be reported as a timeout, never silently read as
    // "the branch doesn't exist" (which would let dispatch carry on).
    assert!(!text.contains("already exists"), "{}", out_text(&out));
    assert!(!f.calls().contains("worktree open"), "{}", f.calls());
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}
