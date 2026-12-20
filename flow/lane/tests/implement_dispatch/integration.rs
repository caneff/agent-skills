//! Integration branches, slices and fork points.

use super::*;

#[test]
fn spec_mode_on_a_multi_slice_spec_creates_and_pushes_its_integration_branch_off_origin_default() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let origin = origin_of(&f, name);
    assert_eq!(git_out(&origin, &["rev-parse", "--verify", "-q", "refs/heads/spec-395"]), git_out(&origin, &["rev-parse", "refs/heads/main"]));
    assert!(out_text(&out).contains("integration branch: spec-395 (created)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_reuses_an_existing_integration_branch_without_moving_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let landed = push_integration_branch(&repo, "spec-395");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&origin_of(&f, name), &["rev-parse", "refs/heads/spec-395"]), landed, "the integration branch moved");
    assert_eq!(git_out(&repo.join(".claude/worktrees/spec-395"), &["rev-parse", "HEAD"]), landed);
    assert!(out_text(&out).contains("integration branch: spec-395 (reused)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_on_a_one_slice_spec_creates_no_integration_branch() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&origin_of(&f, name), &["rev-parse", "--verify", "-q", "refs/heads/spec-395"]), "", "a one-slice spec got an integration branch");
    assert!(out_text(&out).contains("integration branch: none (1 slice)"), "{}", out_text(&out));
}

#[test]
fn spec_mode_refuses_when_its_slice_count_cannot_be_read() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "slices of #395"), "{}", out_text(&out));
}

#[test]
fn a_slice_of_a_spec_with_an_integration_branch_builds_on_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), landed, "the slice did not branch from origin/spec-500");
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
    let prompt = prompt_line(&f);
    assert!(prompt.contains("/implement 395 --tier heavy --controller \"skills-ctl\" -- Slice of spec #500"), "{prompt}");
    assert!(prompt.contains("pr_tail.py --title <title> --ticket <n>, which opens it into spec-500"), "no PR route in the brief: {prompt}");
    // A slice runs the resolver's per-change command like any ticket, never a
    // hard-coded `--changed` narrowing.
    assert!(
        prompt.contains("selector_check.py command --root . --slice --base origin/spec-500"),
        "no per-change command diffing against the spec branch in the brief: {prompt}"
    );
    assert!(!prompt.contains("--changed"), "the brief hard-codes a narrowing: {prompt}");
    assert!(prompt.contains("merge origin/spec-500 in"), "no merge-in base in the brief: {prompt}");
    assert!(prompt.contains("no review wave"), "the brief does not say the slice runs no review wave: {prompt}");
    assert!(out_text(&out).contains("slice of #500 on spec-500"), "{}", out_text(&out));
}

#[test]
fn a_lone_ticket_dispatches_from_origin_default_even_with_an_integration_branch_on_origin() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    // No GH_PARENT_395: the parent endpoint answers 404, no parent.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "", "a lone ticket got a base key");
    let prompt = prompt_line(&f);
    assert!(prompt.contains("/implement 395 --tier heavy --controller \"skills-ctl\" --wait"), "{prompt}");
    assert!(!prompt.to_lowercase().contains("slice"), "{prompt}");
}

#[test]
fn a_slice_whose_spec_has_no_integration_branch_dispatches_from_origin_default() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Another spec's integration branch exists; this slice's spec has none.
    push_integration_branch(&repo, "spec-600");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    // Red here, not below, when a parent with no origin/spec-500 is read as
    // a slice: its worktree add from origin/spec-500 fails.
    assert!(out.status.success(), "a slice of a spec with no integration branch must dispatch from origin/main: {}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
    let prompt = prompt_line(&f);
    assert!(!prompt.to_lowercase().contains("slice"), "{prompt}");
}

#[test]
fn a_parent_that_cannot_be_read_refuses_the_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "parent of #395"), "{}", out_text(&out));
}

#[test]
fn a_clump_mixing_a_slice_with_a_lone_ticket_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "one base"), "{}", out_text(&out));
}

#[test]
fn a_clump_of_slices_of_one_spec_builds_on_its_integration_branch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_PARENT_396", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo.join(".claude/worktrees/implement-395"), &["rev-parse", "HEAD"]), landed);
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
}

#[test]
fn spec_mode_refuses_a_spec_with_no_linked_slices() {
    // A spec is labelled when /to-tickets slices it, so no sub-issue means
    // its slices are not linked, not that it has none.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "0")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has no sub-issues"), "{}", out_text(&out));
    // The refusal names the missing step, not only the link command.
    assert!(out_text(&out).contains("/to-tickets"), "{}", out_text(&out));
}

#[test]
fn a_ticket_whose_body_names_a_parent_with_no_sub_issue_link_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    for body in ["## Parent\n\n#500\n", "Part of [Spec: x](https://github.com/caneff/sudokumaker-custom-constraints/issues/500).\n"] {
        f.reset_home(true);
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "no sub-issue link"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_ticket_whose_body_names_a_parent_this_repo_cannot_place_is_refused_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    for body in ["Part of other/repo#5\n", "## Parent\n\nhttps://github.com/caneff/other/issues/5\n"] {
        f.reset_home(true);
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "no sub-issue link"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_ticket_that_only_quotes_a_parent_line_dispatches_as_a_lone_ticket_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "> Part of #500\n")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_ticket_whose_body_says_its_parent_is_none_dispatches_as_a_lone_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "## Parent\n\nNone\n\n## Blocked by\n\n- #12\n"), ("GH_ISSUE_12", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
}

#[test]
fn an_integration_branch_deleted_on_origin_is_not_read_as_present() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "git {args:?}");
    git(&["fetch", "-q", "origin"]);
    // Deleted on origin itself, as GitHub deletes a branch: this clone's
    // tracking ref survives until a fetch prunes it.
    let origin = origin_of(&f, "sudokumaker-custom-constraints");
    assert!(std::process::Command::new("git").arg("-C").arg(&origin).args(["update-ref", "-d", "refs/heads/spec-500"]).status().unwrap().success());
    assert_ne!(git_out(&repo, &["rev-parse", "--verify", "-q", "origin/spec-500"]), "", "fixture: the stale ref should still be here");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    assert_eq!(git_out(&wt, &["rev-parse", "HEAD"]), git_out(&repo, &["rev-parse", "origin/main"]), "a deleted spec-500 was built on");
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
}

#[test]
fn the_integration_branch_push_never_overwrites_one_pushed_since_the_fetch() {
    let f = Fixture::new();
    f.reset_home(true);
    let name = "sudokumaker-custom-constraints";
    let repo = f.mkfixture(name, "main");
    let origin = origin_of(&f, name);
    // Another session's spec-395, one commit past origin/main, pushed in the
    // gap between this run's fetch and its push. Made in this clone so the
    // commit-identity guard can read it under --force: an object it cannot
    // read is refused by the guard, and the test would pass for that.
    let theirs = String::from_utf8(
        std::process::Command::new("git").arg("-C").arg(&repo).args(["commit-tree", "-m", "theirs", "-p", "origin/main", "origin/main^{tree}"]).output().unwrap().stdout,
    )
    .unwrap()
    .trim()
    .to_string();
    let before = format!("\"$REAL_GIT\" -C '{}' push -q origin {theirs}:refs/heads/spec-395", repo.display());
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3"), ("GIT_BEFORE_PUSH", &before)]);
    let out = f.dispatch_with_git_hang(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario, "no-call-hangs-1458");
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("pushing the integration branch failed"), "{text}");
    assert_eq!(git_out(&origin, &["rev-parse", "refs/heads/spec-395"]), theirs, "the push overwrote another session's spec-395");
}

#[test]
fn dispatch_records_the_sha_a_lone_ticket_branched_from_as_its_fork_point() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let origin_main = git_out(&repo, &["rev-parse", "origin/main"]);
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), origin_main, "{}", out_text(&out));
    assert!(!out_text(&out).contains("integration branch"), "a plain dispatch reports an integration branch: {}", out_text(&out));
}

#[test]
fn dispatch_records_the_sha_a_slice_branched_from_as_its_fork_point() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let landed = push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), landed, "{}", out_text(&out));
}
