//! Tests: the lane binary rebuild after the fast-forward.

use super::*;

fn lane_env(c: &Cleanup) -> (String, String) {
    let log = c.root().join("lane-install.log");
    let bin = c.root().join("installed-bin");
    std::fs::write(&log, "").unwrap();
    std::fs::write(&bin, "OLD\n").unwrap();
    (log.display().to_string(), bin.display().to_string())
}

#[test]
fn rebuilds_after_a_pull_that_changed_the_crate() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r17", true);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    // `flow/lane-install.sh` records the sha it built from on every
    // successful install, so a later run with no pull of its own can still
    // tell whether the binaries are current.
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    assert_eq!(std::fs::read_to_string(&build_sha_file).unwrap().trim(), c.rev(&r, "main"));
}

/// A missing record is untrusted, not a green light — it rebuilds even when
/// the pull that just ran did not touch flow/lane, the same as when it did.
/// `flow/lane-install.sh` always writes the record on success, so this is the
/// recovery path for whatever ran before that existed (a plain install, a
/// lost or corrupted file).
#[test]
fn no_recorded_build_sha_rebuilds_even_when_the_pull_did_not_touch_the_crate() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r18", false);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"));
}

/// The exact failure shape: no record at all (a plain lane-install ran before
/// it existed), and main is already at the tip when this run starts, so this
/// run's own `git pull --ff-only` moves nothing. The old old_head/new_head
/// check read that as "nothing to do"; a missing record must rebuild anyway.
#[test]
fn no_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r23", true);
    // Simulate main already advanced by another process before this run
    // starts, so this run's own `git pull --ff-only` is a no-op.
    c.git_ok(&["-C", r.to_str().unwrap(), "merge", "-q", "--ff-only", "origin/main"]);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("no recorded build sha: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
}

#[test]
fn a_failed_rebuild_reports_the_error_keeps_the_old_binary_and_does_not_fail() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r19", true);
    let env = [("LANE_INSTALL_LOG", log.as_str()), ("LANE_INSTALLED_BIN", bin.as_str()), ("LANE_INSTALL_FAIL", "1")];
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &env);
    assert!(run.ok, "{}", run.text());
    assert!(run.stderr.contains("merge-cleanup: lane rebuild failed, keeping the installed binaries:\ncompile error: boom"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "OLD\n");
    assert_eq!(c.rev(&r, "main"), c.rev(&r, "origin/main"));
}

#[test]
fn a_dry_run_never_rebuilds() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r20", true);
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial", "--dry-run"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && !run.has("rebuilding"), "{}", run.text());
    // The dry-run guard sits after the fast-forward's own `step` call, so a
    // dry run still says what it would have pulled.
    assert!(run.has("would fast-forwarding main in"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "");
}

/// A recorded build sha older than the tip rebuilds even when this run's own
/// pull is a no-op (main already at the tip when this run starts).
#[test]
fn a_stale_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r21", true);
    let stale = c.rev(&r, "main");
    // Simulate main already advanced by another process before this run
    // starts, so this run's own `git pull --ff-only` is a no-op.
    c.git_ok(&["-C", r.to_str().unwrap(), "merge", "-q", "--ff-only", "origin/main"]);
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    std::fs::create_dir_all(build_sha_file.parent().unwrap()).unwrap();
    std::fs::write(&build_sha_file, format!("{stale}\n")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && run.has("flow/lane changed: rebuilding the lane binaries"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "ran\n");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "NEW\n");
    assert_eq!(std::fs::read_to_string(&build_sha_file).unwrap().trim(), c.rev(&r, "main"));
}

/// The mirror case — even when *this run's own* pull moves HEAD onto a commit
/// touching flow/lane (which the old old_head-vs-new_head check alone would
/// read as "rebuild"), a build sha already recorded at that same tip says the
/// binaries are already current and must still skip.
#[test]
fn a_recorded_build_sha_already_at_the_tip_skips_even_when_this_runs_pull_moves_head() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r22", true);
    let tip = c.rev(&r, "origin/main");
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    std::fs::create_dir_all(build_sha_file.parent().unwrap()).unwrap();
    std::fs::write(&build_sha_file, format!("{tip}\n")).unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/trivial"], &[("LANE_INSTALL_LOG", &log), ("LANE_INSTALLED_BIN", &bin)]);
    assert!(run.ok && !run.has("rebuilding"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "");
    assert_eq!(std::fs::read_to_string(&bin).unwrap(), "OLD\n");
    assert_eq!(c.rev(&r, "main"), tip);
}
