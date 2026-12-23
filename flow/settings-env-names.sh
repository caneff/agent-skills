#!/usr/bin/env bash
# settings-env-names — print the name of every variable in the "env" block of a
# Claude Code settings.json, one per line (#3207). Claude Code exports that block
# to every session, so a suite that inherits it passes or fails by when its
# session started. tests/all.sh and backup-sync.sh clear each name before they
# run suites.
#   settings-env-names.sh [settings.json]    default: claude/settings.json beside this script
# Exits 1 with a message on stderr when the file is unreadable, is not JSON, has
# no "env" object, or holds a name that is not a shell variable name: the caller
# must stop, never read that as "nothing to clear".
f=${1:-"$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/claude/settings.json"}
python3 - "$f" <<'PY_EOF'
import json, re, sys
path = sys.argv[1]
try:
    with open(path) as fh:
        env = json.load(fh)["env"]
    if not isinstance(env, dict):
        raise ValueError('"env" is not an object')
    bad = [k for k in env if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k)]
    if bad:
        raise ValueError("not a variable name: %r" % bad[0])
except (OSError, ValueError, KeyError, TypeError) as e:
    sys.exit("settings-env-names: cannot read the env block of %s: %s" % (path, e))
for k in sorted(env):
    print(k)
PY_EOF
