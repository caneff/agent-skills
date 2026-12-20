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
                    wrap-background-jobs.sh worker-stop-alert.sh
                    worker-send-alert.sh worker-alert-lib.sh worker-dirty-stop.sh
                    package.json sync-primary-main.sh require-agent-model.sh)

# Hooks settings.json may call from ~/.claude/hooks: scripts that live outside
# this repo (herdr writes herdr-agent-state.sh there itself).
EXTERNAL_HOOKS=(herdr-agent-state.sh)

# Repo hooks with no settings.json entry on purpose. worker-stop-alert.sh's
# Stop entry was removed 2026-10-04 (flow/claude/OPERATIONS.md,
# the `Stop` hook paragraph under § Wait); re-adding the entry restores it.
UNREGISTERED_BY_DESIGN=(worker-stop-alert.sh)

# Scripts in claude/hooks/ that are sourced, never run as a hook, so no
# settings.json entry exists for them. Named, not matched by a `*-lib.sh`
# glob: a new hook with a library-sounding name must not skip the check.
# install-check.sh fails when a name here no longer exists.
SOURCED_LIBS=(command-scan-lib.sh git-guard-destroyers-lib.sh git-guard-ownership-lib.sh
              git-guard-push-lib.sh git-guard-worker-lib.sh git-guard-testlib.sh worker-alert-lib.sh worker-alert-testlib.sh
              worker-stop-transcript-lib.sh worker-stop-outstanding-lib.sh
              worker-stop-drain-lib.sh worker-stop-alert-testlib.sh teach-lib.sh teach-testlib.sh
              wrap-background-jobs-testlib.sh)
