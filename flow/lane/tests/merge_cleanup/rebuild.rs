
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
    let build_sha_file = c.home().join(".local/state/lane/build-sha");
    assert_eq!(std::fs::read_to_string(&build_sha_file).unwrap().trim(), c.rev(&r, "main"));
}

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

#[test]
fn no_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r23", true);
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
    assert!(run.has("would fast-forwarding main in"), "{}", run.text());
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "");
}

#[test]
fn a_stale_recorded_build_sha_rebuilds_even_when_this_runs_pull_moves_nothing() {
    let c = Cleanup::new();
    let (log, bin) = lane_env(&c);
    let r = c.mk_lane_repo("r21", true);
    let stale = c.rev(&r, "main");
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
