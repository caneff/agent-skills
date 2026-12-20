//! `--clump`.

use super::*;

fn claim_line(n: &str) -> String {
    format!("gh issue edit {n} --repo {SLUG} --remove-label ready-for-agent --add-label in-progress --add-assignee @me")
}

#[test]
fn a_clump_claims_every_ticket_and_names_one_branch_for_the_lowest() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // Named out of order on purpose: the lowest names the branch, not the
    // first one typed.
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "421", "420", "422"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    for n in ["420", "421", "422"] {
        assert!(calls.lines().any(|l| l == claim_line(n)), "#{n} was not claimed: {calls}");
    }
    assert!(out_text(&out).contains("prepared #420 #421 #422 (sonnet, heavy tier, run run-1, plain, subagent)"), "{}", out_text(&out));
    assert!(out_text(&out).contains("branch:   implement-420"), "{}", out_text(&out));
    assert!(printed_prompt(&out).contains("git switch -c implement-420 origin/main"), "{}", out_text(&out));
}

#[test]
fn a_clumps_brief_carries_every_ticket_in_it() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "424", "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(printed_prompt(&out).starts_with("/implement 423 424 --tier heavy --controller subagent --run run-1 -- Clump: "), "{}", out_text(&out));
}

#[test]
fn a_clumps_brief_says_internal_blockers_are_ignored_shas_do_not_survive_a_squash_and_the_report_is_one() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "424", "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let line = printed_prompt(&out);
    for needle in [
        "a blocker that is another ticket of this clump is ignored",
        "per-ticket shas do not survive the squash merge",
        "the PR-up report is one report for the clump, not one per ticket",
    ] {
        assert!(line.contains(needle), "clump brief lacks {needle:?}: {line}");
    }
}

#[test]
fn a_single_tickets_brief_carries_no_clump_note() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "423"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let line = printed_prompt(&out);
    // The brief runs up to its first note, the scratch one: an absent clump
    // note and an absent prompt must not read alike.
    assert!(line.starts_with("/implement 423 --tier heavy --controller subagent --run run-1 -- Scratch: "), "{line}");
    assert!(!line.contains("Clump:"), "{line}");
}

#[test]
fn a_clump_holding_one_unclaimable_ticket_claims_nothing() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_427", "OPEN\tready-for-agent,in-progress\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "425", "426", "427"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "425", "#427 is labelled in-progress"), "{}", out_text(&out));
}

#[test]
fn a_claim_that_fails_partway_releases_the_tickets_already_claimed() {
    // The claim is one gh call per ticket, so "no partial claim" cannot be a
    // pre-check alone: a call that fails after its siblings succeeded has to
    // put them back.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_EDIT_FAIL", "430")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "428", "429", "430"], &scenario);
    assert!(!out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("could not claim #430"), "{}", out_text(&out));
    let calls = f.calls();
    for n in ["428", "429"] {
        assert!(
            calls.lines().any(|l| l
                == format!("gh issue edit {n} --repo {SLUG} --remove-label in-progress --add-label ready-for-agent --remove-assignee @me")),
            "#{n} was claimed and never released: {calls}"
        );
    }
    assert!(!calls.contains("worktree open"), "{calls}");
    assert!(!repo.join(".claude/worktrees/implement-428").exists(), "{calls}");
}

#[test]
fn a_clump_is_always_heavy_even_when_every_ticket_is_documentation() {
    // Light tier lands straight on the default branch with no PR, and the
    // merged PR's closingIssuesReferences is the only record merge-cleanup
    // can clear a clump's claims from — so a light clump would land with
    // every ticket but the branch's own still claimed.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let docs = "OPEN\tdocumentation,ready-for-agent\t";
    let all_docs = with(&default_scenario(), &[("GH_ISSUE_431", docs), ("GH_ISSUE_432", docs)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "431", "432"], &all_docs);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(printed_prompt(&out).contains("/implement 431 432 --tier heavy"), "{}", out_text(&out));
    assert!(!printed_prompt(&out).contains("--tier light"), "{}", out_text(&out));

    // One documentation ticket is unchanged: still light.
    let f2 = Fixture::new();
    f2.reset_home(true);
    let repo2 = f2.mkfixture("sudokumaker-custom-constraints", "main");
    let one = with(&default_scenario(), &[("GH_ISSUE_433", docs)]);
    let out2 = f2.dispatch(&["--repo", repo2.to_str().unwrap(), "433"], &one);
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert!(printed_prompt(&out2).contains("/implement 433 --tier light"), "{}", out_text(&out2));
}

#[test]
fn a_clump_holding_a_ready_for_human_ticket_is_briefed_chris_merges() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_ISSUE_436", "OPEN\tenhancement,ready-for-human\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "435", "436"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    assert!(calls.lines().any(|l| l == claim_line("435")), "{calls}");
    assert!(
        calls.lines().any(|l| l == format!("gh issue edit 436 --repo {SLUG} --add-label in-progress --add-assignee @me")),
        "ready-for-human must survive the claim: {calls}"
    );
    assert!(printed_prompt(&out).contains("/implement 435 436 --tier heavy --controller subagent --chris-merges --run run-1"), "{}", out_text(&out));
    assert!(out_text(&out).contains("prepared #435 #436 (sonnet, heavy tier, Chris merges, run run-1, plain, subagent)"), "{}", out_text(&out));
}

#[test]
fn the_same_ticket_named_twice_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "437", "437"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "437", "#437 is named twice"), "{}", out_text(&out));
}

#[test]
fn a_leading_zero_does_not_make_a_second_ticket() {
    // An issue number is the number: `007` and `7` are one ticket. Compared
    // as text they are two, and the clump would claim and brief the same
    // issue twice while `0437` named the branch.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "0437", "437"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "437", "#437 is named twice"), "{}", out_text(&out));

    let f2 = Fixture::new();
    f2.reset_home(true);
    let repo2 = f2.mkfixture("sudokumaker-custom-constraints", "main");
    let out2 = f2.dispatch(&["--repo", repo2.to_str().unwrap(), "0438"], &default_scenario());
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert!(printed_prompt(&out2).contains("/implement 438 --tier"), "{}", out_text(&out2));
    assert!(printed_prompt(&out2).contains("git switch -c implement-438 origin/main"), "{}", out_text(&out2));
}

// ---- #1701: an explicit clump

#[test]
fn several_numbers_without_clump_are_refused_and_nothing_is_claimed() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "421", "420"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "420", "--clump"), "{}", out_text(&out));
}

#[test]
fn clump_with_one_number_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "420"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "420", "--clump"), "{}", out_text(&out));
}
