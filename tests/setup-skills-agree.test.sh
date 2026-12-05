#!/usr/bin/env bash
# #2274: setup-python-repo and setup-matt-pocock-skills stop contradicting each
# other (audit #24, #25, #26). #24: setup-matt-pocock-skills is user-invoked, so
# step 10 asks the user to type it. #25: a CLAUDE.md that is only `@AGENTS.md`
# (what convert leaves) is a pointer, and the block goes into AGENTS.md. #26: a
# missing `triage` skill skips the vocabulary question and triage-labels.md,
# never label provisioning.
#
# Blind to: whether a model follows the prose; the same contradiction restated
# in words these patterns do not match.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
fail=0
flat() { # <file>: its text on one line, so a re-wrap does not fail a check
  [ -s "$root/$1" ] || { echo "FAIL: $1 missing or empty" >&2; return 1; }
  tr -s '[:space:]' ' ' <"$root/$1"
}
py=$(flat setup-python-repo/SKILL.md) || exit 1
conv=$(flat setup-python-repo/convert.md) || exit 1
mp=$(flat setup-matt-pocock-skills/SKILL.md) || exit 1
has() { # <text> <fixed string> <label>
  case $1 in *"$2"*) ;; *) echo "FAIL: $3: missing '$2'"; fail=1 ;; esac
}
lacks() { # <text> <fixed string> <label>
  case $1 in *"$2"*) echo "FAIL: $3: still says '$2'"; fail=1 ;; esac
}

has "$py" 'Ask me to type `/setup-matt-pocock-skills`' '#24 step 10'
lacks "$py" 'Invoke `setup-matt-pocock-skills`' '#24 step 10'
has "$py" 'you do not read its file and follow it by hand instead' '#24 no by-hand path'

has "$conv" 'reduce `CLAUDE.md` to the one line `@AGENTS.md`' '#25 convert'
has "$mp" 'A `CLAUDE.md` whose only content is the line `@AGENTS.md` is a pointer: edit `AGENTS.md`, creating it if it is missing, and leave `CLAUDE.md` as it is.' '#25 file pick'

lacks "$mp" 'decides whether Section B runs at all' '#26 explore'
lacks "$mp" 'skip the section entirely' '#26 present'
lacks "$mp" 'When Section B ran' '#26 write'
has "$mp" 'whether or not `triage` is installed' '#26 provisioning'

[ "$fail" = 0 ] || exit 1
echo "ok: the two setup skills agree (audit #24, #25, #26)"
