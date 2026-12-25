# shellcheck shell=bash

repoint_bashrc_line() { printf '[ -r "%s" ] && . "%s"  # #1625\n' "$1" "$1"; }

# Links earlier installs made under ~/.claude/hooks, before hooks were called by
# repo path. install.sh removes each one that is still a symlink.
RETIRED_HOOK_LINKS=(block-dangerous-git.sh refresh-landed.sh
                    wrap-background-jobs.sh
                    package.json sync-primary-main.sh require-agent-model.sh)

# Hooks settings.json may call from ~/.claude/hooks: scripts that live outside
# this repo (herdr writes herdr-agent-state.sh there itself).
EXTERNAL_HOOKS=(herdr-agent-state.sh)

UNREGISTERED_BY_DESIGN=()

# Sourced, never run as a hook, so they have no settings.json entry. Named, not
# matched by a `*-lib.sh` glob: a new hook with a library-sounding name must
# not skip the check. install-check.sh fails when a name here no longer exists.
SOURCED_LIBS=(command-scan-lib.sh git-guard-branch-lib.sh git-guard-walk-lib.sh git-guard-destroyers-lib.sh git-guard-ownership-lib.sh
              git-guard-push-lib.sh git-guard-worker-lib.sh git-guard-testlib.sh teach-lib.sh teach-testlib.sh
              wrap-background-jobs-testlib.sh)
