//! Release and resend after a failure past the claim.

use super::*;

/// A step past the claim that fails through `Claim::fail`: a git whose
/// `worktree add` errors and delegates everything else to the real one. The
/// dispatch then prints the release line for every ticket.
fn failed_workspace_add(f: &Fixture, repo: &std::path::Path, n: &str, extra: &[(&str, &str)]) -> std::process::Output {
    let script = format!(
        "#!/bin/sh\ncase \"$*\" in *\"worktree add\"*) echo 'fatal: cannot add worktree' >&2; exit 1;; esac\nexec {} \"$@\"\n",
        which("git").display()
    );
    let path = f.tmp.path().join("bin/git");
    std::fs::write(&path, script).unwrap();
    let mut perms = std::fs::metadata(&path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&path, perms).unwrap();
    f.dispatch(&["--repo", repo.to_str().unwrap(), n], &with(&default_scenario(), extra))
}

#[test]
fn a_stalled_prompt_that_persists_releases_the_claim_closes_the_pane_and_keeps_the_workspace() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_STALL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "399"], &scenario);
    assert!(!out.status.success());
    assert!(out_text(&out).contains("agent_prompt_stalled"), "{}", out_text(&out));
    assert!(repo.join(".claude/worktrees/implement-399").is_dir());
    let calls = f.calls();
    assert!(calls.lines().any(|l| l.starts_with("herdr agent send-keys ") && l.ends_with(" Enter")), "Enter never resent: {calls}");
    assert!(
        calls.lines().any(|l| l == format!("gh issue edit 399 --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
        "the claim was left on a ticket with no worker: {calls}"
    );
    assert!(calls.lines().any(|l| l.starts_with("herdr pane close ")), "the pane was left open: {calls}");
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
fn a_stalled_prompt_followed_by_a_successful_resend_dispatches_normally() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_STALL", "1"), ("HERDR_STALL_RESEND_OK", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "399"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.lines().any(|l| l.starts_with("herdr agent send-keys ") && l.ends_with(" Enter")), "{calls}");
    assert!(!calls.contains("--remove-label in-progress"), "a dispatched worker's claim was released: {calls}");
    assert!(!calls.lines().any(|l| l.starts_with("herdr pane close ")), "{calls}");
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
fn two_concurrent_dispatches_both_leave_their_trust_keys() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo_a = f.mkfixture("race-a", "main");
    let repo_b = f.mkfixture("race-b", "main");
    // Holds each dispatch's seed-trust critical section open long enough that,
    // without the flock, both would read ~/.claude.json before either writes
    // it back — the only way this test can actually witness the lock instead
    // of passing by luck on how fast two processes happen to interleave.
    let scenario = with(&default_scenario(), &[("LANE_SEED_TRUST_DELAY_MS", "200")]);
    let (out_a, out_b) = std::thread::scope(|s| {
        let ta = s.spawn(|| f.dispatch(&["--repo", repo_a.to_str().unwrap(), "501"], &scenario));
        let tb = s.spawn(|| f.dispatch(&["--repo", repo_b.to_str().unwrap(), "502"], &scenario));
        (ta.join().unwrap(), tb.join().unwrap())
    });
    assert!(out_a.status.success(), "{}", out_text(&out_a));
    assert!(out_b.status.success(), "{}", out_text(&out_b));

    let raw = std::fs::read_to_string(f.home().join(".claude.json")).unwrap();
    let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
    let wt_a = repo_a.join(".claude/worktrees/implement-501");
    let wt_b = repo_b.join(".claude/worktrees/implement-502");
    assert_eq!(v["projects"][wt_a.to_str().unwrap()]["hasTrustDialogAccepted"], true, "{raw}");
    assert_eq!(v["projects"][wt_b.to_str().unwrap()]["hasTrustDialogAccepted"], true, "{raw}");
    assert!(v["projects"]["/elsewhere"].is_object(), "{raw}");
}

#[test]
fn the_trust_pre_seed_keeps_claude_jsons_original_permissions() {
    use std::os::unix::fs::PermissionsExt;
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let claude_json = f.home().join(".claude.json");
    std::fs::set_permissions(&claude_json, std::fs::Permissions::from_mode(0o600)).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let mode = std::fs::metadata(&claude_json).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600, "the rewrite widened ~/.claude.json's permissions");
}

#[test]
fn an_empty_controller_flag_falls_back_to_the_session_registry() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "", "409"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(
        f.calls().lines().any(|l| l
            == "herdr agent prompt sudokumaker-custom-constrain-409 /implement 409 --tier heavy --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        "an empty --controller should fall back to the session name, not dispatch with an empty one: {}",
        f.calls()
    );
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
