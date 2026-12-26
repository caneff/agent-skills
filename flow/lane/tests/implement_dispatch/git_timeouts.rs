
use super::*;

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
    let manifest = env!("CARGO_MANIFEST_DIR");
    let sources = rust_sources(std::path::Path::new(&format!("{manifest}/src/bin/implement_dispatch")));
    assert!(sources.iter().any(|p| p.ends_with("run/preflight.rs")), "read {} sources, none of them a module below main.rs: {sources:?}", sources.len());
    let dispatch_src: String = sources.iter().map(|p| std::fs::read_to_string(p).unwrap()).collect();
    // Whitespace-insensitive: rustfmt wraps a call like `run_in(\n None,\n
    // "git",` onto several lines, and a one-line pattern would miss a reverted
    // call once it was reformatted. The patterns below carry no whitespace
    // either.
    let stripped: String = dispatch_src.chars().filter(|c| !c.is_whitespace()).collect();

    let unbounded_direct = [
        "quiet_stdout(\"git\"",
        "quiet_stdout(\"gh\"",
        "quiet_ok(\"git\"",
        "quiet_ok(\"gh\"",
        "run(\"git\"",
        "run(\"gh\"",
        // Any `run_in(`, whatever its dir: `run_in_timeout(` does not contain it.
        "run_in(",
        "command(\"git\"",
        "command(\"gh\"",
        "Command::new(\"git\"",
        "Command::new(\"gh\"",
        "status(\"git\"",
        "status(\"gh\"",
        "quiet_stderr_ok(\"git\"",
        "quiet_stderr_ok(\"gh\"",
    ];
    for pat in unbounded_direct {
        assert!(!stripped.contains(pat), "implement-dispatch still calls the unbounded helper {pat:?} (whitespace-insensitive)");
    }

    // The shared modules keep these unbounded functions for merge-cleanup;
    // implement-dispatch must call their `_timeout` siblings. The trailing "("
    // keeps a pattern from matching its own `_timeout(`/`_bounded(` sibling.
    let unbounded_shared = [
        "git_origin::default_branch(",
        "git_origin::origin_slug(",
        "issue_state::read(",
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
    // Hangs exactly the branch-existence check's ref, not the substring
    // "show-ref": with no `origin/HEAD` in this fixture,
    // `default_branch_timeout` makes its own show-ref call, and a broader
    // pattern would let the asserted "timed out" come from there.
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
