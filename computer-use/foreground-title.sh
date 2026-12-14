#!/usr/bin/env bash
# Is the window in front on the Windows desktop the one meant?
#
#   foreground-title.sh <title-part>
#       the check before a Type (SKILL.md § Before each Type)
#   foreground-title.sh --show <url-or-file> <title-part>
#       open it in Chris's personal Chrome profile, raise that window, and
#       confirm it (flow/claude/VISUAL-INSPECTION.md § Showing me a file)
#
# <title-part> is literal text the window title must hold, any case.
# Exit 0: it is in front. 1: another window is (printed). 2: bad call, or the
# title could not be read; that is never a match.
set -uo pipefail
here="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
powershell="${FOREGROUND_POWERSHELL:-powershell.exe}"
chrome="${FOREGROUND_CHROME:-/mnt/c/Program Files/Google/Chrome/Application/chrome.exe}"

die() { echo "foreground-title: $1" >&2; exit 2; }

target=""
if [ "${1-}" = --show ]; then
  [ $# -eq 3 ] && [ -n "$2" ] || die "usage: --show <url-or-file> <title-part>"
  target=$2
  shift 2
fi
[ $# -eq 1 ] && [ -n "$1" ] || die "one non-empty <title-part> is needed"
expected=$1

ps_args=()
if [ -n "$target" ]; then
  case "$target" in
    http://* | https://*) ;;
    *)
      [ -e "$target" ] || die "no such file: $target"
      target=$(wslpath -w "$target") || die "wslpath failed for $target"
      ;;
  esac
  script=$(wslpath -w "$here/foreground-title.ps1") || die "wslpath failed"
  # Which windows hold the title already: the launch's own window is preferred
  # over these, so a stale copy is not confirmed in its place.
  old=$("$powershell" -NoProfile -ExecutionPolicy Bypass -File "$script" -List "$expected" </dev/null) ||
    die "could not list the open windows"
  old=${old//[$'\r\n']/}
  # Backgrounded: a chrome.exe that starts Chrome stays up as long as it does.
  # Its exit status proves nothing about a window (#1625); the title does.
  "$chrome" --profile-directory=Default "$target" >/dev/null 2>&1 &
  ps_args=(-Raise "$expected")
  [ -z "$old" ] || ps_args+=(-Old "$old")
fi

script=$(wslpath -w "$here/foreground-title.ps1") || die "wslpath failed"
answer=$("$powershell" -NoProfile -ExecutionPolicy Bypass -File "$script" "${ps_args[@]}" </dev/null)
status=$?
# 3: -Raise found no single window to bring forward, or could not bring it.
[ "$status" -eq 0 ] || [ "$status" -eq 3 ] || die "could not read the foreground window"
answer=${answer//$'\r'/}
process=${answer%%$'\t'*}
title=${answer#*$'\t'}
[[ $answer == *$'\t'* && -n $title ]] ||
  die "no foreground window title was read"

why=""
if [[ "${title,,}" != *"${expected,,}"* ]]; then
  why="wanted \"$expected\""
elif [ -n "$target" ] && [ "${process,,}" != chrome ]; then
  why="which is not a Chrome window"
elif [ "$status" -eq 3 ]; then
  why="but the window just opened could not be picked out and raised"
fi
if [ -n "$why" ]; then
  echo "foreground-title: MISMATCH: in front is \"$title\" ($process), $why" >&2
  exit 1
fi
echo "in front: $title ($process)"
