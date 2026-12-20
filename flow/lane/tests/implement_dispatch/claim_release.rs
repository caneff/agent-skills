//! Release and resend after a failure past the claim.

use super::*;

/// A step past the claim that fails through `Claim::fail`: a slice of spec
/// #500 whose git `config` write (the recorded base) errors, every other call
/// going to the real git. The dispatch then prints the release line for every
/// ticket.
fn failed_workspace_add(f: &Fixture, repo: &std::path::Path, n: &str, extra: &[(&str, &str)]) -> std::process::Output {
    push_integration_branch(repo, "spec-500");
    let script = format!(
        "#!/bin/sh\ncase \"$*\" in *\"config branch.\"*) echo 'fatal: cannot write config' >&2; exit 1;; esac\nexec {} \"$@\"\n",
        which("git").display()
    );
    let path = f.tmp.path().join("bin/git");
    std::fs::write(&path, script).unwrap();
    let mut perms = std::fs::metadata(&path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&path, perms).unwrap();
    let parent = format!("GH_PARENT_{n}");
    let scenario = with(&default_scenario(), &[(parent.as_str(), "500")]);
    f.dispatch(&["--repo", repo.to_str().unwrap(), n], &with(&scenario, extra))
}

#[test]
fn a_failure_past_the_claim_prints_each_tickets_release_line() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = failed_workspace_add(&f, &repo, "412", &[]);
    assert!(!out.status.success());
    assert!(
        out_text(&out).contains(&format!("release the ticket: gh issue edit 412 --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
        "{}",
        out_text(&out)
    );
}

#[test]
fn a_failure_past_the_claim_on_a_ready_for_human_ticket_prints_a_release_that_keeps_its_label() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = failed_workspace_add(&f, &repo, "413", &[("GH_LABELS", "ready-for-human")]);
    assert!(!out.status.success());
    let text = out_text(&out);
    assert!(text.contains(&format!("release the ticket: gh issue edit 413 --repo {SLUG} --remove-label in-progress --remove-assignee @me")), "{text}");
    assert!(!text.contains("--add-label ready-for-human"), "{text}");
}

#[test]
fn a_claim_edit_that_fails_without_applying_releases_nothing_for_that_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_EDIT_FAIL", "442")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "442"], &scenario);
    assert!(!out.status.success());
    assert!(out_text(&out).contains("read back: the claim is not on"), "{}", out_text(&out));
    assert!(!f.calls().contains("--remove-label in-progress"), "released a claim that was never set: {}", f.calls());
}

#[test]
fn a_claim_edit_that_errors_after_applying_leaves_the_ticket_unclaimed() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let claims = f.tmp.path().join("claims");
    std::fs::create_dir_all(&claims).unwrap();
    let scenario = with(&default_scenario(), &[("GH_CLAIM_DIR", claims.to_str().unwrap()), ("GH_ISSUE_EDIT_APPLIED_FAIL", "441")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "441"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("could not claim #441"), "{}", out_text(&out));
    assert!(!claims.join("441").exists(), "the claim the failed edit applied is still on the ticket: {}", f.calls());
}

#[test]
fn a_reader_that_closes_early_gets_a_clean_nonzero_exit_no_panic_text() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let (code, stderr) = f.dispatch_broken_pipe(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert_eq!(code, Some(lane::io_safe::BROKEN_PIPE_EXIT), "stderr: {stderr}");
    assert!(!stderr.contains("panicked"), "{stderr}");
    assert!(!stderr.contains("Broken pipe"), "{stderr}");
}
