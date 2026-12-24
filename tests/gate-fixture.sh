# shellcheck shell=bash
# Sourced by the suites that run tests/all.sh over one fixture suite.
# run_gate_fixture <fixtures dir under tests/fixtures> <fixture name>: runs the
# gate in a throwaway repo holding the working tree's tests/all.sh (not HEAD's,
# so an uncommitted fix is what gets tested) and prints its output. Returns the
# gate's exit status, or 99 if the scratch repo could not be built: an unbuilt
# repo yields a gate run over no suites, which exits 0. The caller's cwd is
# inside the repo.
run_gate_fixture() {
  local root scratch rc
  root=$(git rev-parse --show-toplevel) || return 99
  scratch=$(mktemp -d) || return 99
  rc=99
  if mkdir -p "$scratch/tests" \
    && . "$root/tests/seam-env-files.sh" && copy_seam_env_files "$root" "$scratch" \
    && cp "$root/tests/all.sh" "$scratch/tests/all.sh" \
    && cp "$root/tests/fixtures/$1/$2.sh" "$scratch/tests/fixture.test.sh" \
    && git -C "$scratch" init -q \
    && git -C "$scratch" add -A; then
    ( cd "$scratch" && bash tests/all.sh 2>&1 )
    rc=$?
  fi
  rm -rf "$scratch"
  return $rc
}
