# shellcheck shell=bash
# Sourced by install.sh (what to link) and install-check.sh (what must be
# linked and registered), so the two cannot disagree about the hook set or the
# ~/.bashrc line.

repoint_bashrc_line() { printf '[ -r "%s" ] && . "%s"  # #1625\n' "$1" "$1"; }

# Hooks are called by repo path from settings.json (#1942), so a hook is live
# exactly when its entry is: no link under ~/.claude/hooks waits on install.sh.
# These are the links earlier installs made there; install.sh removes each one
# that is still a symlink, and nothing re-creates them.
RETIRED_HOOK_LINKS=(block-dangerous-git.sh refresh-landed.sh
                    wrap-background-jobs.sh
                    package.json sync-primary-main.sh require-agent-model.sh)

# Hooks settings.json may call from ~/.claude/hooks: scripts that live outside
# this repo (herdr writes herdr-agent-state.sh there itself).
EXTERNAL_HOOKS=(herdr-agent-state.sh)

# Repo hooks with no settings.json entry on purpose: none.
UNREGISTERED_BY_DESIGN=()

# Scripts in claude/hooks/ that are sourced, never run as a hook, so no
# settings.json entry exists for them. Named, not matched by a `*-lib.sh`
# glob: a new hook with a library-sounding name must not skip the check.
# install-check.sh fails when a name here no longer exists.
SOURCED_LIBS=(command-scan-lib.sh git-guard-branch-lib.sh git-guard-walk-lib.sh git-guard-destroyers-lib.sh git-guard-ownership-lib.sh
              git-guard-push-lib.sh git-guard-worker-lib.sh git-guard-testlib.sh teach-lib.sh teach-testlib.sh
              wrap-background-jobs-testlib.sh)
