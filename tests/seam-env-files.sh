# shellcheck shell=bash
# Sourced by a fixture that runs a copy of tests/all.sh in a throwaway repo:
# all.sh reads the settings.json env block through flow/settings-env-names.sh
# (#3207), so the copy needs both. copy_seam_files copies those and the runner
# with the modules `--changed` loads (`RUNNER` in tests/suite-edges.py).
copy_seam_env_files() { # copy_seam_env_files <root> <throwaway repo>
  mkdir -p "$2/flow/claude" &&
    cp "$1/flow/settings-env-names.sh" "$2/flow/" &&
    cp "$1/flow/claude/settings.json" "$2/flow/claude/"
}
copy_seam_files() { # copy_seam_files <root> <throwaway repo>
  mkdir -p "$2/tests" &&
    cp "$1/tests/all.sh" "$1/tests/suite-edges.py" "$1/tests/edge_sources.py" "$1/tests/comment_only.py" "$2/tests/" &&
    copy_seam_env_files "$1" "$2"
}
