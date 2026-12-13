//! `--spec`, and `ready-for-human`.

use super::*;

#[test]
fn spec_mode_briefs_implement_spec_in_a_spec_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/spec-395");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));

    let branch = String::from_utf8(
        std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "branch", "--show-current"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(branch.trim(), "spec-395");
    let calls = f.calls();
    let herdr_calls: Vec<&str> = calls
        .lines()
        .filter(|l| l.starts_with("herdr worktree open") || l.starts_with("herdr agent start") || l.starts_with("herdr agent prompt"))
        .collect();
    // 32 chars exactly: the repo part is cut to make room for "-spec-395".
    let name = "sudokumaker-custom-cons-spec-395";
    assert_eq!(name.len(), 32);
    let expected = vec![
        format!("herdr worktree open --cwd {} --path {} --label spec-395 --no-focus --trust-repository", repo.display(), wt.display()),
        format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model opus --plugin-dir {}", mods(&f)),
        format!("herdr agent prompt {name} /implement-spec 395 --slots 3 --controller \"skills-ctl\" --wait --until working --timeout 120000"),
    ];
    assert_eq!(herdr_calls, expected, "herdr calls wrong:\n{herdr_calls:?}");
    assert!(
        calls.contains("gh issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "ticket not claimed: {calls}"
    );
    assert!(out_text(&out).contains("merge-cleanup spec-395"), "{}", out_text(&out));
    assert!(out_text(&out).contains("dispatched #395 (opus, spec, 3 slots, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_without_slots_defaults_to_five_in_the_brief() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("/implement-spec 395 --slots 5 --controller"), "{}", f.calls());
    assert!(out_text(&out).contains("spec, 5 slots"), "{}", out_text(&out));
}

#[test]
fn slots_without_spec_mode_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--slots", "3", "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "--slots"), "{}", out_text(&out));
}

#[test]
fn slots_that_is_not_a_positive_integer_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    for bad in ["three", "0", "-1", ""] {
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", bad], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "--slots"), "--slots {bad:?}: {}", out_text(&out));
    }
}

#[test]
fn spec_mode_refuses_an_issue_without_the_spec_label() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "not labelled spec"), "{}", out_text(&out));
}

#[test]
fn plain_mode_refuses_a_spec_labelled_issue_naming_spec_mode() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "--spec"), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
}

#[test]
fn spec_mode_still_refuses_a_held_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "3"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "in-progress"), "{}", out_text(&out));
}

#[test]
fn help_documents_both_modes() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    for want in [
        "--clump <issue number> <issue number>...",
        "/implement <n>... --tier",
        "--spec <n> [--slots <k>]",
        "/implement-spec <n> --slots <k>",
        "spec-<n>",
        "ready-for-human",
        "--chris-merges",
        "Several issue numbers are one clump",
        "They need --clump",
        "A ticket with an open blocker is refused",
        "the pane is read back",
        "Spec mode refuses when 8 or more spec runs are live",
        "Every mode refuses when 28 implement sessions are live",
        "- **Dispatch cap**",
        "--await-slot",
        "a clump is always heavy",
        "for the lowest number named",
        "Integration branch: a spec with more than one slice",
        "git config branch.implement-<n>.base reads spec-<p>",
        "--subagent --run <run-id>",
        "Subagent mode (--subagent)",
    ] {
        assert!(text.contains(want), "help lacks {want:?}:\n{text}");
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
    assert!(
        calls.lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-410 /implement 410 --tier heavy --controller \"skills-ctl\" --chris-merges --wait --until working --timeout 120000"),
        "{calls}"
    );
    assert!(out_text(&out).contains("dispatched #410 (sonnet, heavy tier, Chris merges, controller skills-ctl)"), "{}", out_text(&out));
}

#[test]
fn a_failure_past_the_claim_on_a_ready_for_human_ticket_only_undoes_in_progress() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A persistent stall releases the claim itself, and that release is the
    // same edit the printed release line is.
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-human"), ("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "411"], &scenario);
    assert!(!out.status.success());
    let calls = f.calls();
    assert!(
        calls.lines().any(|l| l == "gh issue edit 411 --repo caneff/sudokumaker-custom-constraints --remove-label in-progress --remove-assignee @me"),
        "{calls}"
    );
    assert!(!calls.contains("--add-label ready-for-human"), "release re-added ready-for-human, but the claim never removed it: {calls}");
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
fn spec_mode_refuses_a_ready_for_human_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-human")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "413", "--slots", "2"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "413", "ready-for-human"), "{}", out_text(&out));
}

#[test]
fn spec_mode_briefs_the_parsed_slot_count_and_honours_model() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--slots", "007", "--model", "sonnet"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    let name = "sudokumaker-custom-cons-spec-395";
    assert!(calls.lines().any(|l| l == format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model sonnet --plugin-dir {}", mods(&f))), "{calls}");
    assert!(
        calls.lines().any(|l| l
            == format!("herdr agent prompt {name} /implement-spec 395 --slots 7 --controller \"skills-ctl\" --wait --until working --timeout 120000")),
        "{calls}"
    );
}
