#!/usr/bin/env bash
# Run: bash flow/settings-rules.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
settings="${SETTINGS_RULES_SETTINGS:-$here/claude/settings.json}"
fails=0
has() { # has <list: allow|ask> <rule>
  if jq -e --arg l "$1" --arg r "$2" '.permissions[$l] | index($r)' "$settings" >/dev/null 2>&1
  then echo "PASS: permissions.$1 holds $2"
  else echo "FAIL: permissions.$1 has no $2"; fails=1; fi
}
lacks() { # lacks <list: allow|ask> <rule>
  if jq -e --arg l "$1" --arg r "$2" '.permissions[$l] | index($r)' "$settings" >/dev/null 2>&1
  then echo "FAIL: permissions.$1 still holds $2"; fails=1
  else echo "PASS: permissions.$1 dropped $2"; fi
}

# The live e2e lock, narrowed by Chris's ruling: only an e2e.sh run carrying
# --main-monitor or --cursor-bench (which implies it inside the harness, #3073)
# is an `ask` rule, since that run takes over Chris's monitor; a virtual-monitor
# run needs no go. Anchored at the start of a subcommand: a leading `*` matched
# `e2e.sh` and `--main-monitor` anywhere in a command, so a heredoc quoting a
# repo's AGENTS.md was denied in a `-p` run. Asserted by
# behaviour: samples are matched against permissions.ask the way the harness
# matches a Bash rule (code.claude.com/docs/en/permissions: `*` = any text,
# the rule must match the whole subcommand). This models one subcommand; it
# does not split compound commands on `&&`, `;`, `|` or newlines as the
# harness does first, so a sample is one already-split subcommand (the heredoc
# is one command).
matcher_py='import fnmatch, json, sys
ask = json.loads(sys.stdin.read())
patterns = [r[5:-1] for r in ask if r.startswith("Bash(") and r.endswith(")")]
def matches(cmd):
    return [p for p in patterns if fnmatch.fnmatchcase(cmd, p)]
'
e2e_check=$(jq -c '.permissions.ask' "$settings" 2>&1 | python3 -c "$matcher_py"'
tw = "/home/caneff/src/twitch-rules-scroller"
wt = tw + "/.claude/worktrees/implement-9/e2e.sh"
wt2 = "/home/caneff/src/.claude/worktrees/twitch-rules-scroller/implement-9/e2e.sh"
# (start of the command, text that closes it): the -c forms open a quote
starts = [(h, "") for h in ("./e2e.sh", "bash e2e.sh", "bash ./e2e.sh", "sh e2e.sh", "sh ./e2e.sh",
                            tw + "/e2e.sh", "bash " + tw + "/e2e.sh", wt, "bash " + wt, wt2,
                            "bash " + wt2, "job-run --name x ./e2e.sh")]
starts += [("bash -c \"./e2e.sh", "\""), ("sh -c \"./e2e.sh", "\"")]
bad = []
for head, close in starts:
    for tail, want in ((" --main-monitor", True), (" --only foo --main-monitor", True),
                       (" --cursor-bench", True), (" --only foo --cursor-bench", True),
                       ("", False), (" --only foo", False)):
        cmd = head + tail + close
        if bool(matches(cmd)) != want:
            bad.append(("should match" if want else "must not match") + ": " + cmd)
# The 2026-11-13 denial: e2e.sh ~4.7k chars into a heredoc, --main-monitor ~9k
# chars after it (the sizes only make the sample as long as the real one).
heredoc = "cat > f <<\x27PY\x27\n" + "x" * 4600 + " ./e2e.sh --only x " + "y" * 9000 + " --main-monitor\nPY"
for cmd in (heredoc, "echo e2e.sh --main-monitor", "grep -n e2e.sh AGENTS.md; echo --main-monitor",
            "echo e2e.sh --cursor-bench", "grep -n e2e.sh AGENTS.md; echo --cursor-bench"):
    if matches(cmd):
        bad.append("must not match: " + cmd[:40].replace("\n", " "))
bad += ["rule starts with *: " + r for r in ask if r.startswith("Bash(*")]
if bad: print("\n".join(bad))
' 2>&1; echo "rc=$?")
if [ "$e2e_check" = "rc=0" ]
then echo "PASS: ask rules match every e2e.sh --main-monitor and --cursor-bench start form and nothing else, none starts with *"
else echo "FAIL: e2e ask rules:"; echo "$e2e_check"; fails=1; fi

# Every --main-monitor e2e.sh rule has its --cursor-bench twin, and no twin is
# left over (#3073): a new start form added for one flag only goes red here.
if jq -e '.permissions.ask | map(select(test("e2e\\.sh"))) as $e
    | ($e | map(select(contains("--main-monitor")) | sub("--main-monitor"; "--cursor-bench")) | sort) as $want
    | ($want | length) > 0 and $want == ($e | map(select(contains("--cursor-bench"))) | sort)' "$settings" >/dev/null 2>&1
then echo "PASS: the --cursor-bench e2e.sh ask rules match the --main-monitor ones one for one"
else echo "FAIL: the --cursor-bench e2e.sh ask rules do not match the --main-monitor ones"; fails=1; fi

# The auto-mode virtual-monitor allow entry excludes both flags (#3073).
if jq -e '[.autoMode.allow[] | select(startswith("twitch-rules-scroller live e2e runs on the virtual monitor"))]
    | length == 1 and (.[0] | contains("except `--main-monitor` or `--cursor-bench`"))' "$settings" >/dev/null 2>&1
then echo "PASS: the virtual-monitor allow entry excludes --main-monitor and --cursor-bench"
else echo "FAIL: the virtual-monitor allow entry is missing, duplicated, unreadable or does not exclude --main-monitor or --cursor-bench"; fails=1; fi

# Compute pre-authorization, ruled by Chris: `uv run` and
# `job-run`, with the narrower `uv run` paths it makes redundant gone.
has allow 'Bash(uv run:*)'
has allow 'Bash(job-run:*)'
for rule in 'Bash(uv run finders/*)' \
            'Bash(uv run --with google-auth --with requests tools/upton_links/sheet/write_rules.py:*)' \
            'Bash(uv run tools/upton_links/make_links.py:*)' 'Bash(uv run tools/upton_links/make_big.py:*)'; do
  lacks allow "$rule"
done

# The install check runs at every session start: a settings.json that
# stopped being the link drifted for 30 minutes unseen, long after install.sh.
if jq -e '[.hooks.SessionStart[].hooks[].command] | any(test("install-check\\.sh --quiet"))' "$settings" >/dev/null 2>&1
then echo "PASS: SessionStart runs install-check.sh --quiet"
else echo "FAIL: no SessionStart hook runs install-check.sh --quiet"; fails=1; fi

# Transcripts are kept 120 days (#2427): the 30-day default deletes retro and
# ablation evidence before the reviews ADR 0005 schedules can use it.
if jq -e '.cleanupPeriodDays == 120' "$settings" >/dev/null 2>&1
then echo "PASS: cleanupPeriodDays is 120"
else echo "FAIL: cleanupPeriodDays is not 120"; fails=1; fi

# Every hook script is wired: each flow/claude/hooks/*.sh that is not a
# library (*lib.sh, which covers *-lib.sh and *-testlib.sh) or a test
# (*.test.sh) is named by some `command` under settings.json's `hooks` key.
# Matched on the file name, so a repo path and a ~/.claude/hooks/ link both
# count. A script run some other way goes in the allowlist, one line of
# reason each (none today). On 2026-10-04 the whole Stop entry vanished and
# every suite stayed green.
hook_allowlist=()   # entries: "<script>.sh  # why it is not in settings.json"
unwired_hooks() { # unwired_hooks <settings.json> <hooks dir>: prints each unwired script
  local cmds f name seen=0
  cmds=$(jq -c '[.hooks // {} | .[] | .[] | .hooks[]? | .command // empty]' "$1" 2>&1) \
    || { echo "unreadable settings: $cmds"; return; }
  for f in "$2"/*.sh; do
    [ -e "$f" ] || { echo "no hook scripts found in $2"; return; }
    name=$(basename "$f")
    case "$name" in *lib.sh|*.test.sh) continue ;; esac
    seen=1
    [[ " ${hook_allowlist[*]%%#*} " == *" $name "* ]] && continue
    jq -e --arg n "$name" 'any(.[]; test("(^|[^A-Za-z0-9_.-])" + ($n | gsub("\\."; "\\.")) + "($|[^A-Za-z0-9_.-])"))' \
      <<<"$cmds" >/dev/null 2>&1 || echo "$name"
  done
  [ "$seen" = 1 ] || echo "no hook scripts found in $2"
}
check_hooks_wired() { # check_hooks_wired <settings.json> <hooks dir>
  local unwired
  unwired=$(unwired_hooks "$1" "$2")
  if [ -z "$unwired" ]
  then echo "PASS: every hook script in claude/hooks is wired in settings.json"
  else echo "FAIL: hook script(s) not wired in settings.json hooks: $(tr '\n' ' ' <<<"$unwired")"; fails=1; fi
}
hooks_dir="$here/claude/hooks"
check_hooks_wired "$settings" "$hooks_dir"

# Killing OBS or the stream rig waits for Chris's go (twitch-rules-scroller
# AGENTS.md; #2043). Asserted by behaviour, matched the way the e2e rules
# above are, and anchored at the start of a subcommand like them (the
# no-leading-`*` check above covers these rules too).
kill_check=$(jq -c '.permissions.ask' "$settings" 2>&1 | python3 -c "$matcher_py"'
ps = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
cmd = "/mnt/c/Windows/System32/cmd.exe"
# Every launcher form, as (text before the process name, text after it): the
# samples are built from this one table, so a rule with no sample is caught.
kill_heads = [("taskkill.exe /F /IM ", ""), ("taskkill /F /IM ", ""),
 ("/mnt/c/Windows/System32/taskkill.exe /F /IM ", ""), ("cmd.exe /c taskkill /F /IM ", ""),
 (cmd + " /c taskkill /IM ", ""), ("powershell.exe -Command \"taskkill /F /IM ", "\""),
 (ps + " -Command \"taskkill /F /IM ", "\""), ("pwsh -Command \"taskkill /F /IM ", "\""),
 ("bash -c \"taskkill.exe /IM ", "\""), ("bash -lc \"taskkill.exe /IM ", "\""), ("sh -c \"taskkill.exe /IM ", "\"")]
stop_heads = ["powershell.exe -Command ", "powershell.exe -NoProfile -Command ", ps + " -Command ",
 "pwsh -Command ", "cmd.exe /c powershell -Command ", cmd + " /c powershell -Command ",
 "bash -c \"powershell.exe -Command ", "bash -lc \"powershell.exe -Command ", "sh -c \"powershell.exe -Command "]
asks, quiet = [], []
for name, ex in (("obs64", "obs64.exe"), ("stream-rig", "stream-rig.exe")):
    asks += [h + ex + t for h, t in kill_heads]
    asks += [h + "\"Stop-Process -Name " + name + " -Force\"" for h in stop_heads]
    asks += [h + "\"Get-Process " + name + " | Stop-Process\"" for h in stop_heads]
quiet += [h + "chrome.exe" + t for h, t in kill_heads]
quiet += [h + "\"Stop-Process -Name chrome\"" for h in stop_heads]
quiet += [h + "\"Get-Process obs64\"" for h in stop_heads]
quiet += ["grep -n taskkill AGENTS.md; echo obs64", "echo taskkill obs64", "ls docs/obs-layout.md",
 "cat <<\x27X\x27\ntaskkill\nobs64\nX"]
bad = ["should ask: " + c for c in asks if not matches(c)]
bad += ["must not ask: " + c.replace("\n", " ") for c in quiet if matches(c)]
hit = {p for c in asks for p in matches(c)}
bad += ["rule has no sample: " + p for p in patterns
        if ("taskkill" in p or "Stop-Process" in p) and p not in hit]
if bad: print("\n".join(bad)); sys.exit(1)
' 2>&1; echo "rc=$?")
if [ "$kill_check" = "rc=0" ]
then echo "PASS: every taskkill and Stop-Process ask rule has a sample, each launcher form asks for obs64 and stream-rig, and chrome does not"
else echo "FAIL: OBS/stream-rig kill ask rules:"; echo "$kill_check"; fails=1; fi

# crap-audit's radon is exact-pinned (#1983): the auto-mode classifier denied
# the unpinned `uvx radon` as running external code. Every `uvx radon` in the
# skill carries one version, the one uv.lock holds, and permissions.allow and an
# autoMode.allow entry name that same pinned command, so a bump of one without
# the others goes red.
read -r -d '' radon_py <<'PY'
import glob, json, os, re, sys
settings = json.load(open(sys.argv[1], encoding="utf-8"))
root = sys.argv[2]
bad = []
runs = []
for f in sorted(glob.glob(os.path.join(root, "*", "SKILL.md"))):
    for r in re.findall(r"uvx radon(@[^\s]*)?", open(f, encoding="utf-8").read()):
        runs.append(r)
        if not re.fullmatch(r"@\d+(\.\d+)+", r):
            bad.append("unpinned or inexact `uvx radon` in %s: %r" % (os.path.relpath(f, root), r))
if not runs:
    bad.append("no SKILL.md runs `uvx radon`; nothing to check")
versions = {r[1:] for r in runs if r}
if len(versions) > 1:
    bad.append("SKILL.md files pin more than one radon version: %s" % sorted(versions))
lock = re.search(r'name = "radon"\nversion = "([^"]+)"', open(os.path.join(root, "uv.lock"), encoding="utf-8").read())
if not lock:
    bad.append("uv.lock has no radon entry")
for v in versions:
    if lock and lock.group(1) != v:
        bad.append("uvx radon@%s but uv.lock holds radon %s" % (v, lock.group(1)))
for v in versions:
    rule = "Bash(uvx radon@%s cc *)" % v
    if rule not in settings["permissions"]["allow"]:
        bad.append("permissions.allow has no %s" % rule)
    if not any("uvx radon@%s" % v in e for e in settings["autoMode"]["allow"]):
        bad.append("autoMode.allow has no entry naming `uvx radon@%s`" % v)
if bad: print("\n".join(bad)); sys.exit(1)
PY
radon_check=$(python3 -c "$radon_py" "$settings" "$here/.." 2>&1; echo "rc=$?")
if [ "$radon_check" = "rc=0" ]
then echo "PASS: crap-audit pins radon exactly and settings.json allows that pinned command"
else echo "FAIL: radon pin:"; echo "$radon_check"; fails=1; fi

# Witnesses, on copies. A nested run of this file (SETTINGS_RULES_NESTED set,
# so it skips these) on a doctored settings.json proves the check above is
# called and goes red on its own message.
if [ -z "${SETTINGS_RULES_NESTED:-}" ]; then
scratch=$(mktemp -d); trap 'rm -rf "$scratch"' EXIT
nested() { SETTINGS_RULES_NESTED=1 SETTINGS_RULES_SETTINGS="$1" bash "${BASH_SOURCE[0]}" 2>&1; }
jq 'del(.hooks.Stop)' "$settings" >"$scratch/nostop.json"
out=$(nested "$scratch/nostop.json")
if [[ "$out" == *"FAIL: hook script(s) not wired"*worker-stop-alert.sh* ]]
then echo "PASS: deleting the Stop entry fails the suite naming worker-stop-alert.sh"
else echo "FAIL: deleting the Stop entry did not fail naming worker-stop-alert.sh"; fails=1; fi
if [[ "$out" == *"FAIL: hook script(s) not wired"*worker-dirty-stop.sh* ]]
then echo "PASS: deleting the Stop entry names worker-dirty-stop.sh too"
else echo "FAIL: deleting the Stop entry did not name worker-dirty-stop.sh"; fails=1; fi
echo '{ not json' >"$scratch/bad.json"
out=$(unwired_hooks "$scratch/bad.json" "$hooks_dir")
if [[ "$out" == "unreadable settings:"* ]]
then echo "PASS: an unreadable settings.json is reported, not read as wired"
else echo "FAIL: unreadable settings.json was not reported (got: $out)"; fails=1; fi
mkdir "$scratch/empty"
out=$(unwired_hooks "$settings" "$scratch/empty")
if [[ "$out" == "no hook scripts found in"* ]] && [[ "$(unwired_hooks "$settings" "$scratch/nodir")" == "no hook scripts found in"* ]]
then echo "PASS: an empty or missing hooks dir is reported, not read as wired"
else echo "FAIL: empty/missing hooks dir was not reported (got: $out)"; fails=1; fi
mkdir "$scratch/hooks"; touch "$scratch/hooks/new-hook.sh" "$scratch/hooks/x-lib.sh" "$scratch/hooks/x.test.sh" "$scratch/hooks/p.sh" \
  "$scratch/hooks/stop-alert.sh" "$scratch/hooks/q.sh" "$scratch/hooks/r.sh"
cat >"$scratch/s.json" <<'JSON'
{"hooks":{"A":[{"hooks":[{"type":"command","command":"bash /r/flow/claude/hooks/p.sh"},
 {"type":"command","command":"/r/worker-stop-alert.sh"},{"type":"command","command":"/r/q.sh2"},
 {"type":"command","command":"/r/r.sh.bak"}]}]}}
JSON
out=$(unwired_hooks "$scratch/s.json" "$scratch/hooks" | tr '\n' ' ')
if [ "$out" = "new-hook.sh q.sh r.sh stop-alert.sh " ]
then echo "PASS: unwired .sh named; libs, tests, a wired script not; names match exactly at both ends"
else echo "FAIL: expected new-hook.sh q.sh r.sh stop-alert.sh unwired (got: $out)"; fails=1; fi
cat >"$scratch/s.json" <<'JSON'
{"hooks":{"A":[{"hooks":[{"type":"command","command":"/home/u/.claude/hooks/new-hook.sh"},{"type":"command","command":"bash /r/flow/claude/hooks/p.sh"}]}]}}
JSON
out=$(unwired_hooks "$scratch/s.json" "$scratch/hooks" | tr '\n' ' ')
if [ "$out" = "q.sh r.sh stop-alert.sh " ]
then echo "PASS: a repo-path hook and a ~/.claude/hooks link both count as wired"
else echo "FAIL: both wiring forms should count (got: $out)"; fails=1; fi
fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
