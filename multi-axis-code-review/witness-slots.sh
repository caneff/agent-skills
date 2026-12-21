# shellcheck shell=bash
# Sourced by witness-check.sh: the bound on calls running at once. Reads none of the
# caller's variables; `take_slot <here> <root> <max_slots>` is the one entry point, where
# `here` is the directory holding witness_busy.py, `root` a scratch directory for the
# counter's stderr and `max_slots` the `--slots` value, or empty. It returns holding a
# slot on the descriptor it leaves in `slot_fd`, waiting for one as long as it takes, and
# exits 1 when no slot can be locked at all.

# The bound and its reason are witness.md's *The bound*. What the code adds is the
# refusal to guess: a count that cannot be taken means a full box, not an idle one.
count_slots() { # <here> <root> <max_slots>: sets `slots` from the box as it is now
  local here="$1" root="$2" max_slots="$3" room
  if ! { room=$(python3 "$here/witness_busy.py" 2>"$root/busy.err") && [[ "$room" =~ ^[0-9]+$ ]]; }; then
    [ "$count_failure_said" -eq 1 ] ||
      echo "witness check: cannot count the working agents, so the box is read as full: $(cat "$root/busy.err")${room:+ the counter answered '$room'}" >&2
    count_failure_said=1
    room=0
  fi
  slots=$(( room / 3 )); [ "$slots" -gt 4 ] && slots=4; [ "$slots" -lt 1 ] && slots=1
  # The worker count a brief states binds this run too (`--slots`), never raises it.
  [ -z "$max_slots" ] || [ "$slots" -le "$max_slots" ] || slots="$max_slots"
}
take_slot() { # <here> <root> <max_slots>
  local here="$1" root="$2" max_slots="$3" slots counted slot_dir n rc count_failure_said=0
  count_slots "$here" "$root" "$max_slots"
  counted=$SECONDS
  # A slot is a flock on one of `slots` files, held until this run exits, so calls started side by
  # side by one reviewer (or by the three axes) never exceed the bound, and a call over the bound
  # waits for a slot instead of declining: a witness check that refuses because the machine is
  # loaded is worse than a slow one. The covering command is started without the descriptor, so a
  # process it leaves behind never holds a slot.
  slot_dir="${HOME:-/tmp}/.cache/agent-reviews/.witness-slots"
  command -v flock >/dev/null || { echo "witness check: flock is not installed - cannot bound concurrent calls" >&2; exit 1; }
  mkdir -p "$slot_dir" || { echo "witness check: cannot create $slot_dir" >&2; exit 1; }
  while :; do
    for n in $(seq 1 "$slots"); do
      exec {slot_fd}>"$slot_dir/slot.$n" || { echo "witness check: cannot open a slot file in $slot_dir" >&2; exit 1; }
      flock -n "$slot_fd"; rc=$?
      [ "$rc" -ne 0 ] || break 2
      # 1 is contention; anything else (no flock, a filesystem that cannot lock) would wait forever.
      [ "$rc" -eq 1 ] || { echo "witness check: flock failed (exit $rc) on $slot_dir/slot.$n - cannot bound concurrent calls" >&2; exit 1; }
      exec {slot_fd}>&-
    done
    sleep 0.2
    # Count again while waiting (#2233): a queue formed on a busy box speeds up when it frees.
    if [ "$(( SECONDS - counted ))" -ge 5 ]; then count_slots "$here" "$root" "$max_slots"; counted=$SECONDS; fi
  done
}
