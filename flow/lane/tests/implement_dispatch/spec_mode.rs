//! The one mode, `--spec` and `ready-for-human`.

use super::*;

#[test]
fn a_spec_run_is_not_dispatched_from_here() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "--spec only goes with --branch-only or --await-slot"), "{}", out_text(&out));
}

#[test]
fn the_pane_flags_are_gone() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    for flag in [&["--slots", "3"][..], &["--resume"], &["--controller", "x"]] {
        let mut args = vec!["--repo", repo.to_str().unwrap()];
        args.extend(flag);
        args.push("395");
        let out = f.dispatch(&args, &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "unknown flag"), "{flag:?}: {}", out_text(&out));
    }
}

#[test]
fn a_dispatch_without_subagent_is_refused_and_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    // Spelled out by hand: `Fixture::dispatch` adds `--subagent` to a bare call.
    let out = std::process::Command::new(support::bin_path())
        .args(["--repo", repo.to_str().unwrap(), "--run", "run-1", "395"])
        .env("HOME", f.home())
        .env("PATH", f.path_env())
        .env("CALL_LOG", f.call_log())
        .output()
        .unwrap();
    assert!(refused(&out, &f.calls(), &repo, "395", "pass --subagent"), "{}", out_text(&out));
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn plain_mode_refuses_a_spec_labelled_issue_naming_the_session_that_starts_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "is labelled spec; a spec run is started by typing /implement-spec 395"), "{}", out_text(&out));
}

#[test]
fn help_documents_the_one_mode() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    for want in [
        "--clump <issue number> <issue number>...",
        "/implement <n>... --tier",
        "--spec <n> --branch-only",
        "ready-for-human",
        "--chris-merges",
        "Several issue numbers are one clump",
        "They need --clump",
        "A ticket with an open blocker is refused",
        "Every dispatch refuses when 28 workers are live",
        "- **Dispatch cap**",
        "--await-slot",
        "a clump is always heavy",
        "The branch is implement-<n>",
        "branch.implement-<n>.base",
        "--subagent --run <run-id>",
        "the pane path is gone",
    ] {
        assert!(text.contains(want), "help lacks {want:?}:\n{text}");
    }
    for gone in ["--resume", "--slots", "herdr", "resolve-controller"] {
        assert!(!text.contains(gone), "help still names {gone:?}:\n{text}");
    }
}

#[test]
fn a_ready_for_human_ticket_is_claimed_and_briefed_as_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "enhancement,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "410"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(
        calls.lines().any(|l| l
            == "gh issue edit 410 --repo caneff/sudokumaker-custom-constraints --add-label in-progress --add-assignee @me"),
        "ready-for-human ticket not claimed with ready-for-human kept: {calls}"
    );
    assert!(
        !calls.lines().any(|l| l.contains("--remove-label ready-for-human")),
        "claim removed ready-for-human, but it must survive the build as the Chris-merges signal: {calls}"
    );
    assert!(printed_prompt(&out).starts_with("/implement 410 --tier heavy --controller subagent --chris-merges --run run-1 -- "), "{}", out_text(&out));
    assert!(out_text(&out).contains("prepared #410 (sonnet, heavy tier, Chris merges, run run-1, plain, subagent)"), "{}", out_text(&out));
}

#[test]
fn a_claimed_ready_for_human_ticket_still_refuses_a_second_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // What the ticket looks like mid-build: ready-for-human kept, in-progress added.
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "414"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "414", "in-progress"), "{}", out_text(&out));
}

#[test]
fn refuses_an_issue_labelled_both_ready_for_agent_and_ready_for_human() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-agent,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "412"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "412", "both"), "{}", out_text(&out));
}

#[test]
fn a_slice_is_heavy_even_when_it_carries_the_documentation_label() {
    // Light tier pushes to the default branch with no PR, the wrong shape
    // for a slice whatever its label says.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_LABELS", "documentation,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.contains("/implement 395 --tier heavy "), "{prompt}");
    assert!(!prompt.contains("--tier light"), "{prompt}");
    assert!(out_text(&out).contains("heavy tier"), "{}", out_text(&out));
}
