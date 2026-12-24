#!/usr/bin/env bash
# Contract test for what install.sh does to the host around the links: the
# systemd user units, the keyring block, a real file or directory already at a
# link destination, and the ~/.bashrc repoint line. No case builds the lane crate. The hook and
# binary handling is install.test.sh's.
# Run: bash flow/install-host.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"
. "$here/install-test-lib.sh"

fails=0
repo="$tmp/repo"
scratch_repo "$repo"
printf '#!/usr/bin/env bash\nexit 0\n' > "$repo/flow/lane-install.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$repo/flow/install-check.sh"
out=$(HOME="$tmp/home" bash "$repo/flow/install.sh" 2>&1) || { echo "FAIL install.sh exited non-zero with a working systemctl: $out"; fails=1; }

# The nightly backstop's user service and timer are written under the scratch
# HOME. The systemctl stub in install-test-lib.sh keeps the install from
# touching the live user manager.
unit_dir="$tmp/home/.config/systemd/user"
if grep -q '^ExecStart=%h/.local/bin/backstop-nightly$' "$unit_dir/backstop.service" 2>/dev/null \
   && grep -q '^Type=oneshot$' "$unit_dir/backstop.service" \
   && [ "$(readlink "$tmp/home/.local/bin/backstop-nightly")" = "$repo/flow/bin/backstop-nightly" ]; then
  echo "PASS backstop.service runs the linked backstop-nightly"
else
  echo "FAIL backstop.service missing or wrong under the scratch HOME: $(cat "$unit_dir/backstop.service" 2>&1)"; fails=1
fi
if grep -Eq '^OnCalendar=\*-\*-\* 0[0-5]:[0-9:]+$' "$unit_dir/backstop.timer" 2>/dev/null \
   && grep -q '^Persistent=true$' "$unit_dir/backstop.timer" \
   && grep -q '^WantedBy=timers.target$' "$unit_dir/backstop.timer"; then
  echo "PASS backstop.timer is persistent and fires after midnight"
else
  echo "FAIL backstop.timer missing or wrong under the scratch HOME: $(cat "$unit_dir/backstop.timer" 2>&1)"; fails=1
fi

# The seams of the listed repos need cargo, node, npm, uv, gh, git and python3;
# the unit's PATH is replaced, so each one's directory must be on it (on this
# machine cargo is in ~/.cargo/bin, node/npm/uv/gh in ~/.local/bin, git and
# python3 in /usr/bin). powershell.exe is Windows interop, found by name only
# when its directory is on PATH; without it the PowerShell tests in the listed
# repos skip as "no powershell.exe" and the nightly is blind to them (#1800).
unit_path=$(sed -n 's/^Environment=PATH=//p' "$unit_dir/backstop.service" 2>/dev/null)
missing=""
for d in '%h/.cargo/bin' '%h/.local/bin' /usr/bin /mnt/c/Windows/System32/WindowsPowerShell/v1.0; do
  case ":$unit_path:" in *":$d:"*) ;; *) missing="$missing $d" ;; esac
done
if [ -n "$unit_path" ] && [ -z "$missing" ]; then
  echo "PASS backstop.service PATH carries the cargo, ~/.local/bin, /usr/bin and Windows PowerShell directories"
else
  echo "FAIL backstop.service PATH '$unit_path' lacks:$missing"; fails=1
fi

# link()'s move-aside (#1209 C3): a real file already at the destination —
# ~/.claude/settings.json on a machine that predates the symlink — is kept as
# <file>.pre-flow and replaced by the link; a second real file, with a
# .pre-flow already there, is refused rather than moved over the first backup.
# link() is read out of install.sh and run alone, so this case does not pay for
# the cargo installs a whole run makes.
lh="$tmp/linkhome"
run_link() { # run_link <commands>: link() lifted out of install.sh, run with HOME=$lh
  HOME="$lh" here="$repo/flow" bash -c 'set -euo pipefail; link_refused=""; eval "$(sed -n "/^link()/,/^}/p" "$here/install.sh")"; eval "$1"' _ "$1" 2>&1
}
mkdir -p "$lh/.claude"
printf 'legacy\n' > "$lh/.claude/settings.json"
link_out=$(run_link 'link claude/settings.json "$HOME/.claude/settings.json"') || { echo "FAIL link() failed on a real settings.json: $link_out"; fails=1; }
if [ -L "$lh/.claude/settings.json" ] && [ "$(cat "$lh/.claude/settings.json.pre-flow" 2>/dev/null)" = "legacy" ]; then
  echo "PASS a real settings.json is moved to .pre-flow and replaced by the link"
else
  echo "FAIL a real settings.json was not backed up to .pre-flow: $link_out"; fails=1
fi
rm "$lh/.claude/settings.json"
printf 'newer\n' > "$lh/.claude/settings.json"
link_out=$(run_link 'link claude/settings.json "$HOME/.claude/settings.json"; echo "link_refused=$link_refused"'); rc=$?
if [ "$rc" -eq 0 ] && printf '%s' "$link_out" | grep -q '^refusing: ' && printf '%s' "$link_out" | grep -q '^link_refused=1$' \
   && [ "$(cat "$lh/.claude/settings.json.pre-flow")" = "legacy" ] && [ "$(cat "$lh/.claude/settings.json")" = "newer" ]; then
  echo "PASS a second real file is refused, not moved over the first backup, and the install carries on"
else
  echo "FAIL the existing .pre-flow backup was clobbered, the second file lost, or the refusal was fatal (rc=$rc): $link_out"; fails=1
fi

# A real directory at ~/.gemini/config/plugins/chris-flow must be moved outside
# plugins/ (to ~/.gemini/config/chris-flow.pre-flow) so agy does not scan the
# backup as a colliding plugin; a second real directory is refused.
agy_block=$(sed -n '/^agy_plugin_dest=/,/^fi$/p' "$repo/flow/install.sh")
mkdir -p "$lh/.gemini/config/plugins/chris-flow"
printf 'old\n' > "$lh/.gemini/config/plugins/chris-flow/marker"
link_out=$(run_link "$agy_block") || { echo "FAIL agy plugin move-aside failed: $link_out"; fails=1; }
if [ -L "$lh/.gemini/config/plugins/chris-flow" ] \
   && [ "$(readlink "$lh/.gemini/config/plugins/chris-flow")" = "$repo/flow/agy" ] \
   && [ "$(cat "$lh/.gemini/config/chris-flow.pre-flow/marker" 2>/dev/null)" = "old" ] \
   && [ ! -e "$lh/.gemini/config/plugins/chris-flow.pre-flow" ]; then
  echo "PASS a real agy plugin dir is backed up outside plugins/ and replaced by the link"
else
  echo "FAIL agy plugin move-aside did not back up outside plugins/: $link_out"; fails=1
fi
rm "$lh/.gemini/config/plugins/chris-flow"
mkdir -p "$lh/.gemini/config/plugins/chris-flow"
printf 'second\n' > "$lh/.gemini/config/plugins/chris-flow/marker"
link_out=$(run_link "$agy_block; echo \"link_refused=\$link_refused\""); rc=$?
if [ "$rc" -eq 0 ] && printf '%s' "$link_out" | grep -q '^refusing: ' \
   && printf '%s' "$link_out" | grep -q '^link_refused=1$' \
   && [ "$(cat "$lh/.gemini/config/chris-flow.pre-flow/marker")" = "old" ] \
   && [ "$(cat "$lh/.gemini/config/plugins/chris-flow/marker")" = "second" ]; then
  echo "PASS a second real agy plugin dir is refused without clobbering the first backup"
else
  echo "FAIL second real agy plugin dir was not refused cleanly (rc=$rc): $link_out"; fails=1
fi

# The interop repoint: ~/.bashrc is in no repo, so install.sh carries the line
# a new herdr pane shell needs, keeps a backup of what it edits, and adds the
# line once. A real interactive bash reading that file is the proof.
br="$tmp/br"
scratch_repo "$br"
printf '#!/usr/bin/env bash\nexit 0\n' > "$br/flow/lane-install.sh"
br_home="$tmp/br-home"; mkdir -p "$br_home"
printf '# theirs\n' > "$br_home/.bashrc"
out=$(HOME="$br_home" bash "$br/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(grep -c 'wsl-interop-repoint' "$br_home/.bashrc")" = 1 ] \
   && [ "$(head -n1 "$br_home/.bashrc")" = "# theirs" ]; then
  echo "PASS install.sh appends the repoint line to an existing ~/.bashrc"
else
  echo "FAIL the repoint line was not appended (rc=$rc): $out"; fails=1
fi
if [ "$(cat "$br_home/.bashrc.pre-wsl-interop" 2>/dev/null)" = "# theirs" ]; then
  echo "PASS the ~/.bashrc edit keeps a backup"
else
  echo "FAIL no backup of ~/.bashrc"; fails=1
fi
printf '# later edit\n' >> "$br_home/.bashrc"
HOME="$br_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(grep -c 'wsl-interop-repoint' "$br_home/.bashrc")" = 1 ] \
   && [ "$(cat "$br_home/.bashrc.pre-wsl-interop")" = "# theirs" ]; then
  echo "PASS a second install adds no second line and keeps the first backup"
else
  echo "FAIL a second install changed the line count or the backup"; fails=1
fi
# The script only needs to prove it ran: a marker in place of the real one.
printf 'export REPOINT_RAN=yes\n' > "$br/flow/bin/wsl-interop-repoint.sh"
# The system bashrc may print its own lines first, so read the last of them.
got=$(HOME="$br_home" bash --rcfile "$br_home/.bashrc" -ic 'printf %s "$REPOINT_RAN"' 2>/dev/null)
if [ "${got##*$'\n'}" = yes ]; then
  echo "PASS an interactive shell reading that ~/.bashrc sources the script"
else
  echo "FAIL an interactive shell did not source the script: [$got]"; fails=1
fi
rm "$br/flow/bin/wsl-interop-repoint.sh"
# bash itself says "no job control" here with no terminal, so look for our path.
got=$(HOME="$br_home" bash --rcfile "$br_home/.bashrc" -ic 'echo started' 2>&1)
if [[ "$got" == *started ]] && [[ "$got" != *wsl-interop-repoint* ]]; then
  echo "PASS a checkout without the script still starts a silent shell"
else
  echo "FAIL a missing script broke or noised up the shell: [$got]"; fails=1
fi
nonl_home="$tmp/nonl-home"; mkdir -p "$nonl_home"
printf 'export THEIRS=1' > "$nonl_home/.bashrc"
cp "$root/flow/bin/wsl-interop-repoint.sh" "$br/flow/bin/wsl-interop-repoint.sh"
HOME="$nonl_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(head -n1 "$nonl_home/.bashrc")" = "export THEIRS=1" ] \
   && [ "$(grep -c '^\[ -r .*wsl-interop-repoint' "$nonl_home/.bashrc")" = 1 ]; then
  echo "PASS a ~/.bashrc with no last newline keeps both lines whole"
else
  echo "FAIL a ~/.bashrc with no last newline was corrupted: $(cat "$nonl_home/.bashrc")"; fails=1
fi
fresh_home="$tmp/fresh-home"
HOME="$fresh_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(grep -c 'wsl-interop-repoint' "$fresh_home/.bashrc" 2>/dev/null)" = 1 ] && [ ! -e "$fresh_home/.bashrc.pre-wsl-interop" ]; then
  echo "PASS a machine with no ~/.bashrc gets the line and no empty backup"
else
  echo "FAIL a missing ~/.bashrc was not handled"; fails=1
fi

# The Gemini usage refresh (#2252): both units are symlinks into the repo's flow/systemd/, the timer
# fires every 15 minutes, and the service runs the gate's `--refresh`.
if [ "$(readlink "$unit_dir/gemini-usage-refresh.timer")" = "$repo/flow/systemd/gemini-usage-refresh.timer" ] \
   && [ "$(readlink "$unit_dir/gemini-usage-refresh.service")" = "$repo/flow/systemd/gemini-usage-refresh.service" ] \
   && grep -q '^OnUnitActiveSec=15min$' "$unit_dir/gemini-usage-refresh.timer" \
   && grep -q '^WantedBy=timers.target$' "$unit_dir/gemini-usage-refresh.timer" \
   && grep -q '^ExecStart=.* %h/.agents/skills/implement/gemini-usage-gate.py --refresh$' "$unit_dir/gemini-usage-refresh.service"; then
  echo "PASS the gemini-usage-refresh units are linked, every 15 minutes, running the gate's --refresh"
else
  echo "FAIL the gemini-usage-refresh units are missing or wrong under the scratch HOME: $(ls -la "$unit_dir" 2>&1)"; fails=1
fi

# A failed `systemctl --user enable` fails the install and says why (a timer
# that is not enabled never fires). Everything else is made to succeed, so the
# non-zero exit can only come from the unit step; the install above, with a
# working systemctl, is the control.
failbin="$tmp/failbin"; mkdir -p "$failbin"
printf '#!/usr/bin/env bash\n[ "$2" = enable ] && exit 1\nexit 0\n' > "$failbin/systemctl"
chmod +x "$failbin/systemctl"
out=$(PATH="$failbin:$PATH" HOME="$tmp/sysd-home" bash "$repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "could not enable backstop.timer" \
   && [ -L "$tmp/sysd-home/.local/bin/job-run" ]; then
  echo "PASS a failed systemctl enable fails the install and names the timer"
else
  echo "FAIL a failed systemctl enable did not fail the install (rc=$rc): $out"; fails=1
fi

# The keyring block (#3040): a headless Chromium asking D-Bus for a secret
# store must start nothing, so both units are masked and both D-Bus names get a
# user override whose Exec fails. The systemctl stub records what it was asked.
kbin="$tmp/kbin"; mkdir -p "$kbin"
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nexit 0\n' "$tmp/systemctl.log" > "$kbin/systemctl"
chmod +x "$kbin/systemctl"
k_home="$tmp/k-home"; dbus_dir="$k_home/.local/share/dbus-1/services"
out=$(PATH="$kbin:$PATH" HOME="$k_home" bash "$repo/flow/install.sh" 2>&1) || { echo "FAIL install.sh exited non-zero installing the keyring block: $out"; fails=1; }
for name in org.freedesktop.secrets org.gnome.keyring; do
  f="$dbus_dir/$name.service"
  if [ "$(grep -v '^#' "$f" 2>/dev/null)" = "[D-BUS Service]
Name=$name
Exec=/bin/false" ]; then
    echo "PASS the $name D-Bus override runs /bin/false"
  else
    echo "FAIL the $name D-Bus override is missing or wrong: $(cat "$f" 2>&1)"; fails=1
  fi
done
if grep -qx -- '--user mask gnome-keyring-daemon.service gnome-keyring-daemon.socket' "$tmp/systemctl.log" 2>/dev/null; then
  echo "PASS install.sh masks the keyring service and socket"
else
  echo "FAIL the keyring units were not masked: $(cat "$tmp/systemctl.log" 2>&1)"; fails=1
fi
before=$(cat "$dbus_dir"/*)
out=$(PATH="$kbin:$PATH" HOME="$k_home" bash "$repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(cat "$dbus_dir"/*)" = "$before" ] && [ "$(ls "$dbus_dir" | wc -l)" = 2 ]; then
  echo "PASS a second install leaves the two overrides as they were"
else
  echo "FAIL a second install changed the keyring overrides (rc=$rc): $(ls "$dbus_dir" 2>&1) $out"; fails=1
fi
# A mask that fails fails the install and names it; the overrides still land.
maskfail="$tmp/maskfail"; mkdir -p "$maskfail"
printf '#!/usr/bin/env bash\n[ "$2" = mask ] && exit 1\nexit 0\n' > "$maskfail/systemctl"
chmod +x "$maskfail/systemctl"
out=$(PATH="$maskfail:$PATH" HOME="$tmp/mask-home" bash "$repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "could not mask gnome-keyring-daemon" \
   && [ -f "$tmp/mask-home/.local/share/dbus-1/services/org.freedesktop.secrets.service" ]; then
  echo "PASS a failed mask fails the install, names the units, and the overrides still land"
else
  echo "FAIL a failed mask was not reported (rc=$rc): $out"; fails=1
fi

# A failed lane build (#3263) is the last step: it fails the install, yet the
# units and the install check all ran before it.
lane_repo="$tmp/lane-repo"
scratch_repo "$lane_repo"
printf '#!/usr/bin/env bash\ntouch "%s"\nexit 0\n' "$tmp/check-ran" > "$lane_repo/flow/install-check.sh"
printf '#!/usr/bin/env bash\necho lane-build-broke >&2\nexit 1\n' > "$lane_repo/flow/lane-install.sh"
lane_home="$tmp/lane-home"
out=$(HOME="$lane_home" bash "$lane_repo/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "lane-build-broke" \
   && [ -f "$lane_home/.config/systemd/user/backstop.timer" ] \
   && [ -f "$lane_home/.config/systemd/user/gemini-usage-refresh.timer" ] \
   && [ -f "$tmp/check-ran" ]; then
  echo "PASS a failed lane build fails the install after the units are written"
else
  echo "FAIL a failed lane build skipped the rest of the install or exited 0 (rc=$rc): $out"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
