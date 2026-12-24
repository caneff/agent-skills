//! `--subagent`.

use super::*;

/// A dispatch of slice #395 of spec #500 in `--subagent` mode, run `run-1`.
fn subagent_slice(extra: &[(&'static str, &'static str)], args: &[&str]) -> (Fixture, std::path::PathBuf, std::process::Output) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_PARENT_396", "500")]), extra);
    let mut argv = vec!["--repo", repo.to_str().unwrap(), "--subagent"];
    argv.extend(args);
    let out = f.dispatch(&argv, &scenario);
    (f, repo, out)
}

#[test]
fn subagent_mode_refuses_a_relative_hooks_path_naming_no_directory() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".githooks"), &repo);
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &default_scenario());
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("a subagent's worktree would not run the commit-identity guard"), "{}", out_text(&out));
}

#[test]
fn subagent_mode_claims_records_the_base_and_prints_the_slice_prompt() {
    let (f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(
        calls.contains("issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "not claimed as a plain dispatch claims: {calls}"
    );
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "spec-500");
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 --tier heavy --controller subagent --run run-1 -- Slice of spec #500: "), "{prompt}");
    assert!(prompt.contains("selector_check.py command --root . --slice --base origin/spec-500"), "no slice note: {prompt}");
    assert!(prompt.contains("git switch -c implement-395 origin/spec-500"), "{prompt}");
}

#[test]
fn subagent_mode_makes_no_worktree_branch_or_pane() {
    let (f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
    assert_eq!(git_out(&repo, &["rev-parse", "--verify", "-q", "refs/heads/implement-395"]), "");
    // The reflog's oldest entry is the fork point once the slice switches in;
    // a sha recorded now would be a guess at where it will start.
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.forkpoint"]), "");
    let calls = f.calls();
    for banned in ["herdr worktree", "herdr pane", "herdr agent start", "herdr agent prompt"] {
        assert!(!calls.contains(banned), "{banned}: {calls}");
    }
}

#[test]
fn subagent_mode_ignores_the_worktree_claude_code_makes_for_it() {
    // The subagent's worktree is `.claude/worktrees/agent-<id>`, made by
    // Claude Code after the prep: the prep is the last chance to ignore it.
    let (_f, repo, out) = subagent_slice(&[], &["--run", "run-1", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    std::fs::create_dir_all(repo.join(".claude/worktrees/agent-a1b2")).unwrap();
    std::fs::write(repo.join(".claude/worktrees/agent-a1b2/f"), "x").unwrap();
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "the subagent's worktree shows in git status");
}

#[test]
fn subagent_mode_reports_a_stripped_documentation_label() {
    let (_f, _repo, out) = subagent_slice(
        &[("GH_LABELS", "documentation,ready-for-agent"), ("GH_BODY", "Reword the step in `multi-axis-code-review/SKILL.md` § 6.")],
        &["--run", "run-1", "395"],
    );
    assert!(out.status.success(), "{}", out_text(&out));
    let prepared = support::stdout(&out).lines().find(|l| l.starts_with("prepared ")).unwrap_or("").to_string();
    assert!(
        prepared.contains("documentation label stripped: #395 names multi-axis-code-review/SKILL.md"),
        "{prepared}"
    );
}

#[test]
fn subagent_mode_carries_the_clump_and_chris_merges() {
    let (_f, _repo, out) = subagent_slice(&[("GH_LABELS", "ready-for-human")], &["--run", "run-1", "--clump", "396", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 396 --tier heavy --controller subagent --chris-merges --run run-1 -- Slice of spec #500"), "{prompt}");
    assert!(prompt.contains("-- Clump: "), "{prompt}");
}

/// A dispatch in `--subagent` mode of a ticket with no spec parent.
fn subagent_plain(args: &[&str]) -> (Fixture, std::path::PathBuf, std::process::Output) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let mut argv = vec!["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1"];
    argv.extend(args);
    let out = f.dispatch(&argv, &default_scenario());
    (f, repo, out)
}

#[test]
fn subagent_mode_prints_a_plain_tickets_prompt_and_creates_nothing() {
    let (f, repo, out) = subagent_plain(&["395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress"), "not claimed: {}", f.calls());
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 --tier heavy --controller subagent --run run-1"), "{prompt}");
    assert!(!prompt.contains("Slice of spec"), "{prompt}");
    assert!(prompt.contains("git switch -c implement-395 origin/main"), "{prompt}");
    assert!(support::stdout(&out).contains("run run-1, plain, subagent"), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
    assert_eq!(git_out(&repo, &["rev-parse", "--verify", "-q", "refs/heads/implement-395"]), "");
    assert_eq!(git_out(&repo, &["config", "--get", "branch.implement-395.base"]), "");
    for banned in ["herdr worktree", "herdr pane", "herdr agent start", "herdr agent prompt"] {
        assert!(!f.calls().contains(banned), "{banned}: {}", f.calls());
    }
}

#[test]
fn subagent_mode_prints_a_plain_clumps_prompt() {
    let (_f, _repo, out) = subagent_plain(&["--clump", "396", "395"]);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.starts_with("/implement 395 396 --tier heavy --controller subagent --run run-1"), "{prompt}");
    assert!(prompt.contains("-- Clump: "), "{prompt}");
    assert!(prompt.contains("git switch -c implement-395 origin/main"), "{prompt}");
}

#[test]
fn subagent_mode_names_a_scratch_folder_for_the_lowest_ticket() {
    // A subagent inherits its session's scratchpad, so every sibling writes
    // there; the lowest ticket is what tells two workers' folders apart.
    let (_f, _repo, plain) = subagent_plain(&["--clump", "396", "395"]);
    let (_g, _repo2, slice) = subagent_slice(&[], &["--run", "run-1", "395"]);
    for out in [plain, slice] {
        assert!(out.status.success(), "{}", out_text(&out));
        let prompt = printed_prompt(&out);
        assert!(prompt.contains("under `<scratchpad>/395/`"), "no per-ticket scratch folder: {prompt}");
        assert!(!prompt.contains("<scratchpad>/396/"), "{prompt}");
    }
}

#[test]
fn subagent_mode_still_refuses_a_blocked_plain_ticket_before_the_claim() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&default_scenario(), &[("GH_BODY", "Blocked by #12"), ("GH_STATE_12", "open")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open"), "{}", out_text(&out));
}

#[test]
fn subagent_mode_refuses_the_flags_that_cannot_go_with_it() {
    for (args, want) in [
        (vec!["395"], "--subagent needs --run"),
        (vec!["--run", "run-1", "--controller", "x", "395"], "unknown flag: --controller"),
        (vec!["--spec", "395"], "--spec only goes with --branch-only"),
        (vec!["--await-slot"], "--await-slot takes only"),
    ] {
        let (f, repo, out) = subagent_slice(&[], &args);
        assert!(refused(&out, &f.calls(), &repo, "395", want), "{args:?}: {}", out_text(&out));
    }
}
